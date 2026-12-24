"""
Tests for battery backups (app/collectors/ups.py): asking them, finding them, and what's said about them.

Run with: pytest tests/test_ups.py
"""

import asyncio
import socketserver
import threading

import pytest
from pysnmp.proto.rfc1902 import Integer32, OctetString

from app.collectors.ups import MIB, UpsCollector, look_for_one
from app.config import DEFAULTS
from app.models import Status
from app.settings import Settings
from app.snmp import Snmp

from .pretend_switch import PretendSwitch

FULL = {"ups.mfr": "APC", "ups.model": "Back-UPS ES 700G", "ups.status": "OL", "battery.charge": "100", "battery.runtime": "2400", "ups.load": "21"}


class NutTalk(socketserver.StreamRequestHandler):
    """Answers the way a NUT server does."""

    def handle(self):
        """One question, one answer."""
        asked, said = self.rfile.readline().decode().strip(), self.server.said
        if self.server.refuse:
            lines = ["ERR ACCESS-DENIED"]
        elif asked == "LIST UPS":
            lines = ["BEGIN LIST UPS", *(f'UPS {name} "{about}"' for name, about in self.server.shared), "END LIST UPS"]
        else:
            lines = [f"BEGIN {asked}", *(f'VAR ups {name} "{value}"' for name, value in said.items()), f"END {asked}"]
        self.wfile.write("\n".join([*lines, ""]).encode())


@pytest.fixture
def nut():
    """A pretend NAS sharing a UPS."""
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), NutTalk)
    server.said, server.shared, server.refuse, server.daemon_threads = dict(FULL), [("ups", "Description unavailable")], False, True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()


def look(nut, how="nut", host="127.0.0.1", ups="ups", snmp=None):
    """One UPS's card."""
    collector = UpsCollector([{"id": "u-1", "how": how, "host": host, "ups": ups, "name": "UPS on Main NAS"}], DEFAULTS, snmp, nut.server_address[1] if nut else 9)
    (card,) = asyncio.run(collector.collect())
    return card, {check.name: check for check in card.checks}


def test_a_ups_shared_by_a_nas(nut):
    assert asyncio.run(look_for_one("127.0.0.1", port=nut.server_address[1])) == [{"how": "nut", "host": "127.0.0.1", "ups": "ups", "name": ""}]
    card, checks = look(nut)
    assert card.status == Status.OK and checks["Mains"].detail == "On" and card.extra["on_battery"] is False
    assert [(g.label, g.value) for g in card.gauges] == [("Battery", 100), ("Load", 21), ("Would last", 40.0)] and card.info["Model"] == "Back-UPS ES 700G"


@pytest.mark.parametrize("changed, name, status, words", [
    ({"ups.status": "OB DISCHRG", "battery.charge": "71", "battery.runtime": "1380"}, "Mains", Status.WARN, "Off. Running on its battery, about 23 min left"),
    ({"ups.status": "OB LB", "battery.charge": "9", "battery.runtime": "100"}, "Mains", Status.CRIT, "Off. Running on its battery, about 2 min left"),
    ({"ups.status": "OL CHRG", "battery.charge": "30"}, "Battery", Status.OK, "30%, charging"),
    ({"ups.status": "OL", "battery.charge": "30"}, "Battery", Status.WARN, "30%, and not charging"),
    ({"ups.status": "OL RB"}, "Battery health", Status.WARN, "It's worn out. Fit a new one, or it won't last through a power cut"),
    ({"ups.load": "97"}, "Load", Status.CRIT, "97% (red at 95%)")])
def test_what_it_says_when_something_is_wrong(nut, changed, name, status, words):
    nut.said.update(changed)
    _, checks = look(nut)
    assert (checks[name].status, checks[name].detail) == (status, words)


def test_when_it_cant_be_asked(nut):
    nut.refuse = True
    assert "won't share it" in look(nut)[1]["Connection"].detail and asyncio.run(look_for_one("127.0.0.1", port=nut.server_address[1])) == []
    card, checks = look(None)
    assert checks["Connection"].status == Status.CRIT and "on_battery" not in card.extra, "nobody knows, so it isn't a power cut"


def test_a_ups_with_its_own_network_card():
    answers = {f"{MIB}.1.1.0": OctetString("Eaton"), f"{MIB}.1.2.0": OctetString("5P 1150"), f"{MIB}.2.1.0": Integer32(2), f"{MIB}.2.3.0": Integer32(34), f"{MIB}.2.4.0": Integer32(98),
               f"{MIB}.4.1.0": Integer32(3), f"{MIB}.4.4.1.5.1": Integer32(18)}
    one = PretendSwitch(answers)
    snmp = Snmp(timeout=.3, tries=1, port=one.port)
    assert asyncio.run(look_for_one("127.0.0.1", snmp, ["wrong", "looking-only"], port=9)) == [{"how": "snmp", "host": "127.0.0.1", "ups": "looking-only", "name": ""}]
    card, checks = look(None, "snmp", ups="looking-only", snmp=Snmp(timeout=.3, tries=1, port=one.port))
    assert checks["Mains"].detail == "On" and card.info["Make"] == "Eaton" and [g.value for g in card.gauges] == [98, 18, 34]
    one.change({**answers, f"{MIB}.4.1.0": Integer32(5)})
    assert look(None, "snmp", ups="looking-only", snmp=Snmp(timeout=.3, tries=1, port=one.port))[0].extra["on_battery"] is True
    # A switch answers SNMP too, but not these questions.
    one.change({"1.3.6.1.2.1.1.1.0": OctetString("A switch")})
    assert asyncio.run(look_for_one("127.0.0.1", Snmp(timeout=.3, tries=1, port=one.port), ["looking-only"], port=9)) == []
    one.close()


def test_one_that_was_removed_isnt_found_again_unless_its_asked_for(tmp_path):
    settings, found = Settings(tmp_path), {"how": "nut", "host": "192.168.1.31", "ups": "ups", "name": ""}
    assert settings.add_ups(found, "UPS on Main NAS") and not settings.add_ups(found, "UPS on Main NAS"), "it's only added once"
    (entry,) = settings.values["ups"]["watch"]
    assert entry["name"] == "UPS on Main NAS" and settings.remove_ups(entry["id"]) and not settings.remove_ups(entry["id"])
    assert not settings.add_ups(found, "UPS") and settings.add_ups(found, "UPS", wanted=True) and settings.values["ups"]["not"] == []


def test_adding_a_ups_by_hand_asks_it_first(client, auth, nut, monkeypatch):
    from app import main
    monkeypatch.setattr("app.main.look_for_one", lambda host, snmp, names: look_for_one(host, port=nut.server_address[1]))
    assert client.post("/api/checks", headers=auth, json={"name": "Office UPS", "type": "ups", "how": "ping", "host": "127.0.0.1"}).status_code == 200
    (entry,) = main.settings.values["ups"]["watch"]
    assert entry["how"] == "nut" and not any(c["name"] == "Office UPS" for c in main.settings.values["watch"]["checks"])
    assert "Battery backups" in client.get("/api/settings/backup", headers=auth).text
    assert client.request("DELETE", f"/api/devices/ups:{entry['id']}", headers=auth).status_code in (200, 404)
    main.settings.values["ups"].update(watch=[], **{"not": []})
