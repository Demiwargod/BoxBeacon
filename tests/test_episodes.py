"""
Tests for the box that opens when an event is pressed: what a problem means
(app/meanings.py), and the story around it (app/episodes.py).
"""

import re
import time
from pathlib import Path

import pytest

from app.device_types import TYPES
from app.episodes import AROUND, episode, runs, spell_out
from app.meanings import MEANINGS, WHAT, explain, split
from app.models import Check, Device, Status

ROOT = Path(__file__).resolve().parent.parent
HOUR, DAY = 3600, 86400
NOW = 1_800_000_000.0


def event(number, ts, status, summary="Connection – Offline", device="unifi:ap", name="Lounge"):
    """One line from the list of changes."""
    return {"id": number, "ts": ts, "device_id": device, "device_name": name, "category": "network", "old_status": "ok", "new_status": status, "summary": summary}


def story(chosen, mine, others=(), where=None, kind="wifi", now=NOW):
    """The box for one of these events."""
    everything = [*mine, *others]
    return episode(chosen, mine, lambda start, end: [e for e in everything if start <= e["ts"] <= end], lambda one: kind,
                   where or {"to": "", "to_name": "", "port": "", "link": ""}, now)


# ------------------------------------------------------------------ what it means
def test_every_check_has_a_meaning():
    """A check that somebody adds to Box Beacon needs its meaning adding too, or pressing it says nothing."""
    code = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "app").rglob("*.py"))
    agents = (ROOT / "agents/python/boxbeacon_agent.py").read_text(encoding="utf-8") + (ROOT / "agents/windows/boxbeacon-agent.ps1").read_text(encoding="utf-8-sig")
    found = set(re.findall(r'\bCheck\("([^"]+)"', code)) | set(re.findall(r'"name": "([A-Z][^"]*)", "level"', agents)) | set(re.findall(r"Add-Issue '([^']+)'", agents))
    found |= set(re.findall(r'metric\(\s*"([A-Z][^"]+)"', code))
    found |= {"Disk C:", "Disk /", "Volume DataVol1", "Pool 1", "Disk 3 SMART", "Drive Samsung 990", "Fan 2", "CPU temp", "GPU temp", "Black toner", "Cyan ink"}  # named after what the device has
    assert len(found) > 30
    for name in found - {"Controller"}:  # that one is only ever OK
        assert explain(name, "", "server")["means"], f"app/meanings.py doesn't say what '{name}' means"


@pytest.mark.parametrize("check, detail, kind, words", [
    ("Connection", "Getting ready", "wifi", "loading this access point's settings again"), ("Connection", "Offline", "wifi", "UniFi lost touch with this access point"),
    ("Connection", "Offline", "switch", "UniFi lost touch with this switch"), ("Connection", "Updating", "firewall", "The gateway was installing new firmware"),
    ("Connection", "Port 40 of Core has nothing on it: it's off or unplugged", "switch", "had no link"), ("Connection", "Not answering", "switch", "SNMP"),
    ("Connection", "HTTP 401", "storage", "key or password"), ("API", "Connection refused", "automation", "wasn't listening"), ("Reachable", "No reply", "plug", "didn't answer"),
    ("Reachable", "403 Forbidden (address not allowed)", "website", ""), ("Reachable", "Port 80 closed or filtered", "app", "Nothing answered on that port"),
    ("Agent", "No report for 5m", "server", "agent on it stopped reporting"), ("Docker", "Restarting: photos", "server", "kept stopping and starting"),
    ("Docker health", "Unhealthy: wiki", "server", "its own test of itself was failing"), ("Printer", "Paper jam", "printer", "stopped until someone went to it"),
    ("Black toner", "4% left", "printer", "nearly used up"), ("Certificate", "Runs out in 5 days", "website", "runs out soon"), ("Disk C:", "96%", "computer", "nearly full")])
def test_what_a_problem_means_fits_the_device(check, detail, kind, words):
    said = explain(check, detail, kind)
    assert said["means"] and said["do"] and words in said["means"]


def test_meanings_are_whole_sentences_without_gaps():
    for check, detail, means, do in MEANINGS:
        assert means.endswith(".") and do.endswith("."), (check, detail)
        for text in (means, do):
            assert set(re.findall(r"\{(\w+)\}", text)) <= {"it"}, text
    assert set(WHAT) <= set(TYPES)
    assert explain("Something nobody has heard of", "", "server") == {"means": "", "do": ""}


def test_a_summary_comes_apart():
    assert split("Connection – Offline (+2 more)") == ("Connection", "Offline")
    assert split("Agent – No report for 5m") == ("Agent", "No report for 5m")
    assert split("All checks OK") == ("All checks OK", "") and split("") == ("", "")


# ------------------------------------------------------------------ the story
def test_from_going_wrong_to_ok_again():
    mine = [event(1, NOW - 600, "warn", "Connection – Getting ready"), event(2, NOW - 580, "crit"), event(3, NOW - 500, "ok", "All checks OK")]
    for pressed in mine:  # any line of it opens the same story
        told = story(pressed, mine)
        assert (told["started"], told["ended"], told["lasted"], told["stage"]) == (NOW - 600, NOW - 500, "2 minutes", "crit")
        assert told["check"] == "Connection" and "access point" in told["means"]
        assert [step["stage"] for step in told["steps"]] == ["warn", "crit", "ok"]


def test_one_that_is_still_going_on():
    mine = [event(1, NOW - 2 * HOUR, "crit")]
    told = story(mine[0], mine)
    assert told["ended"] is None and told["lasted"] == "2 h 00 m" and told["steps"] == []


def test_how_often_counts_only_the_same_sort_of_thing():
    mine, number = [], 0
    for days in (40, 20, 6, 3, 1):
        number += 2
        mine += [event(number, NOW - days * DAY, "crit"), event(number + 1, NOW - days * DAY + 60, "ok")]
    mine += [event(90, NOW - 2 * DAY, "warn", "Firmware – Update available"), event(91, NOW - 2 * DAY + 60, "ok")]
    told = story(mine[8], mine)
    assert (told["week"], told["month"]) == (3, 4)
    assert story(mine[10], mine)["week"] == 1


def test_a_switch_that_went_first_is_where_to_start():
    core = {"to": "switch:core", "to_name": "Core", "port": "8", "link": "cable"}
    mine = [event(1, NOW, "crit"), event(2, NOW + 60, "ok")]
    others = [event(3, NOW + 30, "crit", device="nas", name="NAS1"), event(4, NOW - 10, "crit", device="switch:core", name="Core"), event(5, NOW + 40, "ok", device="nas", name="NAS1"),
              event(6, NOW + AROUND + 5, "crit", device="late", name="Too late to count")]
    told = story(mine[0], mine, others, core)
    assert [(o["name"], o["through"]) for o in told["others"]] == [("Core", True), ("NAS1", False)]
    assert told["suggests"] == "Core, which it's connected through, had a problem at the same time. Start there."


def test_a_program_and_the_machine_it_runs_on():
    host = {"to": "agent:docker", "to_name": "Docker host", "port": "", "link": "inside"}
    mine = [event(1, NOW, "warn", "Latency – 102 ms", device="watched:added:dns", name="AdGuard page")]
    busy = event(2, NOW, "warn", "CPU – 97%", device="agent:docker", name="Docker host")
    assert story(mine[0], mine, [busy], host, "app")["suggests"] == "Docker host, which it runs on, had a problem at the same time. Start there."
    # Another container being unhealthy has nothing to do with this one.
    assert story(mine[0], mine, [{**busy, "summary": "Docker health – Unhealthy: wiki"}], host, "app")["suggests"] == "They may have the same cause."
    assert "look at the program itself" in story(mine[0], mine, (), host, "app")["suggests"]


def test_what_it_suggests_when_the_switch_was_fine():
    mine, core = [event(1, NOW, "crit")], {"to": "switch:core", "to_name": "Core", "port": "8", "link": "cable"}
    alone = story(mine[0], mine, where=core)["suggests"]
    assert "most likely the access point itself, its power, its cable or its port on Core" in alone
    assert "its link to Core" in story(mine[0], mine, where={**core, "link": "wifi"})["suggests"]
    assert "most likely" not in story(mine[0], mine, where=core, kind="mobile")["suggests"]  # a phone that leaves has no fault
    many = [event(n, NOW, "crit", device=f"d{n}", name=f"Thing {n}") for n in range(10, 30)]
    told = story(mine[0], mine, many, core)
    assert "look for something they share" in told["suggests"] and len(told["others"]) == 12 and told["more"] == 8


def test_two_changes_in_the_same_second_stay_in_order():
    mine = [event(2, NOW, "ok"), event(1, NOW, "crit"), event(3, NOW + 5, "crit")]
    assert [[e["id"] for e in run] for run in runs(mine)] == [[1, 2], [3]]


@pytest.mark.parametrize("seconds, words", [(0, "1 second"), (1, "1 second"), (40, "40 seconds"), (89.7, "90 seconds"), (120, "2 minutes"), (3599, "1 h 00 m"), (11520, "3 h 12 m"), (3 * DAY, "3 days")])
def test_how_long_is_easy_to_read(seconds, words):
    assert spell_out(seconds) == words


# ------------------------------------------------------------------ through the web server
def test_press_an_event(client, auth):
    from app.main import store

    ap = Device(id="unifi:unifi:press", name="Hall", category="network", source="unifi:unifi", info={"Model": "U6 Pro", "IP": "192.168.1.9"}, checks=[Check("Connection", Status.OK, "Online")])
    store.upsert(ap)
    try:
        for status, words in ((Status.CRIT, "Offline"), (Status.OK, "Online")):
            store.upsert(Device(id=ap.id, name=ap.name, category="network", source=ap.source, info=ap.info, checks=[Check("Connection", status, words)]))
        shown = client.get("/api/events?device=unifi:unifi:press", headers=auth).json()
        assert [e["new_status"] for e in shown][:2] == ["ok", "crit"] and len({e["id"] for e in shown}) == len(shown)
        told = client.get(f"/api/events/{shown[1]['id']}", headers=auth).json()
        assert told["name"] == "Hall" and told["type"] == "wifi" and "UniFi lost touch with this access point" in told["means"] and told["ended"]
        assert client.get("/api/events/999999", headers=auth).status_code == 404
        assert client.get(f"/api/events/{shown[1]['id']}").status_code == 401
    finally:
        client.delete("/api/devices/unifi:unifi:press", headers=auth)
        store.devices.pop("unifi:unifi:press", None)


def test_a_problem_somebody_can_still_see_says_what_it_means(client, auth):
    """The same words are on the Issues page, for a problem that's still there."""
    from app import main

    main.store.upsert(Device(id="ping:jam", name="Office printer", category="service", source="ping", checks=[Check("Printer", Status.CRIT, "Paper jam")]))
    try:
        for later in (0, 90, 300):  # a problem has to last a little while before it's an issue
            main.look_for_issues(time.time() + later)
        ours = [i for i in client.get("/api/issues", headers=auth).json()["issues"] if i["device_id"] == "ping:jam"]
        assert ours, "a printer that has stopped makes an issue"
        one = client.get(f"/api/issues/{ours[0]['id']}", headers=auth).json()
        assert "stopped until someone went to it" in one["means"] and one["do"]
    finally:
        main.store.devices.pop("ping:jam", None)
