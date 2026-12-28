"""
Tests for app/wall_web.py - the network's half of the wall screen.

The screen has no sign-in, so the first thing checked is that nothing private
gets into it. Then that it's right: anything with a problem is on it, coloured
and named, whatever the network looks like. And that it can be read: no name
over another name or over somebody else's circle.
"""

import json
import random

import pytest

from app.joins import INTERNET, Thing, work_out
from app.wall_names import from_circle, in_halves
from app.wall_web import SMALLEST, WallWeb, is_dns, network_day
from app.web_layout import overlap, text_width


def mac(n: int) -> str:
    """A made-up hardware address."""
    return f"02:00:00:{n >> 16 & 255:02x}:{n >> 8 & 255:02x}:{n & 255:02x}"


def office(aps=2, switches=1, wired=6, phones=12, sites=1, managed=True, router=True, seed=1):
    """A made-up network, the way Network.picture() gives it: (joins, things, what to say about each)."""
    pick, number, things = random.Random(seed), iter(range(1, 9999)), []
    if router:
        things.append((Thing("unifi:gate", "Office router", "gateway", {mac(next(number))}), "router"))
    if managed:
        things.append((Thing("switch:core", "Main switch", "switch", {mac(next(number))}, behind="unifi:gate" if router else "", ports=48), "switch"))
        things += [(Thing(f"switch:{n}", f"Room {n} switch", "switch", {mac(next(number))}, behind="switch:core", ports=24), "switch") for n in range(switches)]
        things += [(Thing(f"ap:{n}", f"Room {n} AP", "wifi", {mac(next(number))}, behind=pick.choice(["switch:core", *(f"switch:{k}" for k in range(switches))])), "wifi") for n in range(aps)]
    where = lambda *of: pick.choice(of) if managed and of else ""
    things += [(Thing(f"pc:{n}", f"Machine number {n}", "device", {mac(next(number))}, behind=where("switch:core", *(f"switch:{k}" for k in range(switches)))), pick.choice(["computer", "server", "storage", "printer"])) for n in range(wired)]
    things += [(Thing(f"mac:{n}", f"Somebody's phone {n}", "device", {mac(next(number))}, behind=where(*(f"ap:{k}" for k in range(aps))), watched=False), "mobile") for n in range(phones)]
    things += [(Thing(f"web:{n}", f"Website {n}", "outside"), "website") for n in range(sites)]
    facts = {t.id: {"name": t.name, "type": kind, "stage": "ok", "device": t.id if t.watched else "", "address": f"192.168.7.{n}", "mac": min(t.macs, default=""), "model": "Secret Model 9", "summary": "Disk nearly full"}
             for n, (t, kind) in enumerate(things)}
    return work_out([t for t, _ in things], {}), {t.id: t for t, _ in things}, {INTERNET: {"name": "Internet", "stage": "ok", "type": "connection", "device": "connection:internet"}, **facts}


def named(web: dict) -> dict:
    """What's on the web with a name: {name: spot}."""
    return {" ".join(s["words"]): s for s in web["spots"] if "words" in s}


# ------------------------------------------------------------------ nothing private
def test_nothing_private_is_sent():
    joined, things, facts = office()
    sent = json.dumps(WallWeb().view(joined, things, facts, {"pc:1": "down"}))
    for private in ("192.168", "02:00:00", "unifi:", "switch:", "pc:", "mac:", "ap:", "Secret Model", "Disk nearly", "Somebody's phone"):
        assert private not in sent, private
    for spot in json.loads(sent)["spots"]:
        assert set(spot) <= {"x", "y", "size", "kind", "stage", "icon", "full", "words", "anchor", "word_x", "word_y", "joined"}


def test_a_switch_nobody_has_named_keeps_its_stand_in_to_itself():
    """What Box Beacon calls something without a name has the end of its hardware address in it."""
    joined, things, facts = office()
    things["switch:0"].watched, facts["switch:0"] = False, {**facts["switch:0"], "name": "TP-Link switch 00:03", "device": "", "real_name": False}
    web = WallWeb().view(joined, things, facts, {})
    assert "TP-Link" not in json.dumps(web) and "Main switch" in named(web)
    facts["switch:0"].update(name="Stores switch", real_name=True)
    assert "Stores switch" in named(WallWeb().view(joined, things, facts, {}))


# ------------------------------------------------------------------ what's on it
def test_only_what_matters_has_a_name():
    joined, things, facts = office(wired=20)
    web = WallWeb().view(joined, things, facts, {"pc:3": "crit", "pc:4": "warn", "ap:1": "down"})
    names = named(web)
    assert {"Office router", "Main switch", "Room 0 switch", "Room 0 AP", "Internet", "Website 0"} <= set(names)
    assert names["Machine number 3"]["stage"] == "crit" and names["Machine number 4"]["stage"] == "warn" and names["Room 1 AP"]["stage"] == "down"
    assert not any(f"Machine number {n}" in names for n in range(20) if n not in (3, 4))
    assert sum(s["kind"] == "dot" for s in web["spots"]) == 18 + 12 and all("words" not in s and "icon" not in s for s in web["spots"] if s["kind"] == "dot")


def test_on_a_small_network_everything_watched_has_a_name():
    joined, things, facts = office(managed=False, wired=6, phones=0)
    assert {f"Machine number {n}" for n in range(6)} <= set(named(WallWeb().view(joined, things, facts, {})))


def test_something_no_switch_has_seen_is_on_the_middle_as_a_best_guess():
    """It's in trouble and it's on the circle, so it has to be on the web too."""
    joined, things, facts = office(wired=20)
    things["agent:files"] = Thing("agent:files", "File server", "device")
    facts["agent:files"] = {"name": "File server", "type": "server", "stage": "purple", "device": "agent:files"}
    joined.unplaced.append("agent:files")
    web = WallWeb().view(joined, things, facts, {"agent:files": "purple"})
    lost = web["spots"].index(named(web)["File server"])
    a, b, how = next(line for line in web["lines"] if lost in line[:2])
    assert how == "guess" and {a, b} == {lost, web["spots"].index(named(web)["Main switch"])} and web["spots"][lost]["stage"] == "purple"
    assert "agent:files" not in joined.joins, "the Map still says it isn't on it yet"


def test_nothing_to_watch_is_no_web():
    joined, things, facts = work_out([], {}), {}, {INTERNET: {"name": "Internet", "stage": "ok", "type": "connection", "device": ""}}
    assert WallWeb().view(joined, things, facts, {}) is None
    things["mac:1"], facts["mac:1"] = Thing("mac:1", "A phone", watched=False), {"name": "A phone", "type": "mobile", "stage": "ok", "device": ""}
    assert WallWeb().view(joined, things, facts, {}) is None


def test_without_a_router_or_a_switch_there_is_still_a_middle():
    joined, things, facts = office(managed=False, router=False, wired=3, phones=0, sites=0)
    assert "Internet" in named(WallWeb().view(joined, things, facts, {}))
    facts[INTERNET]["device"] = ""  # and nobody watches the internet either: it may not have any
    web = WallWeb().view(joined, things, facts, {})
    assert "Network" in named(web) and "Internet" not in named(web) and len(web["spots"]) == 4


def test_the_internet_going_down_shows():
    joined, things, facts = office()
    web = WallWeb().view(joined, things, facts, {"connection:internet": "down"})
    assert named(web)["Internet"]["stage"] == "down" and named(web)["Internet"]["icon"] == "internet"


def test_how_each_thing_is_now_comes_from_the_dashboard():
    """The network's own picture can be 20 seconds old, and the circle beside it isn't."""
    joined, things, facts = office()
    facts["pc:1"]["stage"] = "ok"
    assert named(WallWeb().view(joined, things, facts, {"pc:1": "down"}))["Machine number 1"]["stage"] == "down"


def test_a_colour_nobody_has_heard_of_is_unknown():
    """A switch nobody can see is "guess" on the Map, and that means nothing here."""
    joined, things, facts = office()
    facts["mac:1"]["stage"] = "guess"
    assert {s["stage"] for s in WallWeb().view(joined, things, facts, {})["spots"]} == {"ok", "unknown"}


# ------------------------------------------------------------------ working it out no more than needed
def test_the_layout_is_only_worked_out_again_when_something_changes(monkeypatch):
    from app import wall_web

    done, real = [], wall_web.lay_out
    monkeypatch.setattr(wall_web, "lay_out", lambda *a, **k: done.append(1) or real(*a, **k))
    joined, things, facts = office(wired=20)
    web = WallWeb()
    first = web.view(joined, things, facts, {"pc:1": "warn"})
    again = web.view(joined, things, facts, {"pc:1": "warn"})
    assert first == again and len(done) == 1
    worse = web.view(joined, things, facts, {"pc:1": "warn", "pc:2": "down"})  # now that one needs a name
    assert len(done) == 2 and "Machine number 2" in named(worse)
    web.view(joined, things, facts, {"pc:1": "warn", "pc:2": "down"}, tall=True)
    web.view(joined, things, facts, {"pc:1": "warn", "pc:2": "down"})
    assert len(done) == 3, "a tall screen and a wide one each keep their own"


# ------------------------------------------------------------------ it can be read
def boxes(web: dict) -> list[tuple]:
    """The space each name fills: (which spot, its box, the name)."""
    size, out = web["words"], []
    for n, s in enumerate(web["spots"]):
        if "words" in s:
            wide = max(text_width(line, size) for line in s["words"])
            left = s["word_x"] - {"start": 0, "end": wide, "middle": wide / 2}[s["anchor"]]
            out.append((n, (left, s["word_y"] - size * .75, left + wide, s["word_y"] + size * 1.18 * (len(s["words"]) - 1)), " ".join(s["words"])))
    return out


class Circle:
    """A spot the way from_circle() wants it."""

    def __init__(self, spot: dict):
        self.x, self.y, self.size = spot["x"], spot["y"], spot["size"]


@pytest.mark.parametrize("tall", [False, True])
def test_no_name_is_over_another_name_or_a_circle(tall):
    """On networks of every size, with all sorts of things wrong."""
    for seed in range(40):
        pick = random.Random(seed)
        joined, things, facts = office(pick.randint(0, 9), pick.randint(0, 7), pick.randint(0, 40), pick.randint(0, 120), pick.randint(0, 6), pick.random() > .2, pick.random() > .1, seed)
        watched = [one for one, t in things.items() if t.watched]
        stages = {one: pick.choice(["warn", "crit", "purple", "down"]) for one in pick.sample(watched, min(len(watched), pick.randint(0, 6)))}
        web = WallWeb().view(joined, things, facts, stages, tall)
        if not web:
            continue
        places = boxes(web)
        for k, (n, box, name) in enumerate(places):
            for m, spot in enumerate(web["spots"]):
                assert m == n or spot["kind"] == "dot" or from_circle(box, Circle(spot)) > -3, (seed, name, "is over", spot.get("words"))
            for _, other, name2 in places[k + 1:]:
                assert overlap(box, other) < .05 * (box[2] - box[0]) * (box[3] - box[1]), (seed, name, "is over the name", name2)


def test_whatever_has_a_problem_always_has_its_name():
    """However crowded the network is: it's what the screen is there to show."""
    for seed in range(60):
        pick = random.Random(seed)
        joined, things, facts = office(pick.randint(2, 14), pick.randint(1, 10), pick.randint(5, 50), pick.randint(20, 160), pick.randint(0, 6), seed=seed)
        stages = {one: pick.choice(["warn", "crit", "purple", "down"]) for one in pick.sample([one for one, t in things.items() if t.watched], 3)}
        shown = named(WallWeb().view(joined, things, facts, stages, bool(seed % 2)))
        for one, stage in stages.items():
            assert shown.get(facts[one]["name"], {}).get("stage") == stage, (seed, facts[one]["name"])


def test_a_long_name_goes_on_two_lines_as_evenly_as_it_can():
    assert in_halves("Workshop switch") == ["Workshop", "switch"] and in_halves("Back of the loading bay") == ["Back of the", "loading bay"] and in_halves("NAS1") == []


def test_everything_is_inside_the_picture_and_nothing_is_drawn_as_big_as_a_dinner_plate():
    for size in (dict(managed=False, wired=0, phones=0, sites=0), dict(managed=False, wired=2, phones=0, sites=0), {}, dict(aps=8, switches=6, wired=40, phones=150, sites=5)):
        for tall in (False, True):
            web = WallWeb().view(*office(**size), {}, tall)
            left, top, wide, high = web["frame"]
            assert wide >= SMALLEST[tall] and high >= SMALLEST[not tall]
            for s in web["spots"]:
                assert left <= s["x"] - s["size"] and s["x"] + s["size"] <= left + wide and top <= s["y"] - s["size"] and s["y"] + s["size"] <= top + high


def test_the_tall_one_is_taller():
    three = office(aps=4, switches=3, wired=20, phones=60)
    (_, _, wide, high), (_, _, wide2, high2) = WallWeb().view(*three, {})["frame"], WallWeb().view(*three, {}, tall=True)["frame"]
    assert wide > high and high2 / wide2 > 1.3 * high / wide


def test_a_small_network_is_drawn_on_both_sides():
    joined, things, facts = office(managed=False, wired=8, phones=0)
    spots = named(WallWeb().view(joined, things, facts, {}))
    assert sum(spots[f"Machine number {n}"]["x"] > 0 for n in range(8)) == 4
    middle = [abs(sum(s["y"] for name, s in spots.items() if name.startswith("Machine") and (s["x"] > 0) == right)) for right in (False, True)]
    assert max(middle) < 40, "each side is level with the middle"


# ------------------------------------------------------------------ the bars under it
def device(name, kind, history=(0,) * 48, address=""):
    """A device the way the dashboard's state has it."""
    return {"name": name, "type": kind, "history": list(history), "address": address}


def test_the_networks_bars():
    down = [0] * 40 + [5] * 8
    rows = network_day([device("Internet", "connection"), device("AdGuard", "app", down, "192.168.7.2:53"), device("Backup DNS", "server", address="192.168.7.3:53"), device("Office router", "router"),
                        device("Main switch", "switch"), device("Reception AP", "wifi"), device("Yard AP", "wifi", down), device("File server", "server", down, "192.168.7.9")], 7)
    assert [r["label"] for r in rows] == ["Internet", "DNS", "Office router", "Main switch", "Wi-Fi"]
    assert rows[1]["uptime"] == rows[4]["uptime"] == 83.3 and rows[4]["history"] == down and rows[0]["uptime"] == 100
    assert "192.168" not in json.dumps(rows)


def test_more_switches_than_there_is_room_for():
    """The ones with trouble keep a bar of their own. The rest share one, which shows the worst of them."""
    devices = [device("Internet", "connection"), device("Office router", "firewall"), *(device(f"Switch {n}", "switch", [0] * 47 + [{3: 5, 6: 2, 8: 1}.get(n, 0)]) for n in range(12)), device("AP", "wifi")]
    rows = network_day(devices, 6)
    assert [r["label"] for r in rows] == ["Internet", "Office router", "Switch 3", "Switch 6", "10 more", "Wi-Fi"]
    assert rows[4]["history"][-1] == 1, "what they share is as bad as the worst of them"
    assert len(network_day(devices, 2)) == 5 and len(network_day(devices, 40)) == 15


def test_bars_with_nothing_in_them():
    assert network_day([]) == []
    rows = network_day([device("New switch", "switch", ()), {"name": "Old one", "type": "wifi"}])
    assert [(r["label"], r["history"], r["uptime"]) for r in rows] == [("New switch", [], None), ("Wi-Fi", [], None)]
    half = network_day([device("A", "wifi", [None] * 47 + [0]), device("B", "wifi", [None] * 46 + [3, 0]), device("C", "wifi", ())])[0]
    assert half["history"] == [None] * 46 + [3, 0] and half["uptime"] == 50


@pytest.mark.parametrize("address, dns", [("192.168.7.2:53", True), ("dns.example.com:53", True), ("[fd00::2]:53", True), ("fd00::53", False), ("192.168.7.53", False), ("192.168.7.2:5353", False), ("", False), (None, False), (":53", False)])
def test_what_counts_as_a_dns_server(address, dns):
    assert is_dns(address) is dns
