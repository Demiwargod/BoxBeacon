"""
Tests for working out what's plugged into what (app/joins.py).

A small made-up office is used all the way through: a gateway, a main switch
that says what's on each port, a second one that does too, access points, and
simple switches that say nothing at all.
"""

from app.joins import INTERNET, Thing, hidden_id, work_out


def mac(n: int) -> str:
    """A made-up hardware address, each from a different maker."""
    return f"{n * 4:02x}:11:22:33:44:55"


def things(*extra) -> list[Thing]:
    """The office: gateway 1, core switch 2, second switch 3, access point 4, NAS 5, printer 6."""
    return [Thing("gate", "Gateway", "gateway", {mac(1)}), Thing("core", "Core", "switch", {mac(2)}, ports=50), Thing("second", "Second", "switch", {mac(3)}, ports=8),
            Thing("ap", "Lounge", "wifi", {mac(4)}, behind="gate"), Thing("nas", "NAS", "device", {mac(5)}), Thing("printer", "Printer", "device", {mac(6)}), *extra]


def sees(**ports) -> dict:
    """What a switch says: sees(p46=[1], p8=[4]) is address 1 on port 46 and address 4 on port 8."""
    return {mac(n): (port[1:], True) for port, numbers in ports.items() for n in numbers}


CORE = {"p46": [1], "p8": [4], "p25": [5], "p40": [3, 6]}
SECOND = {"p1": [1, 2, 4, 5], "p5": [6]}


def test_each_device_goes_on_the_nearest_switch():
    """The printer is seen by both switches. It's on the second, because the second is on the far side of the core."""
    out = work_out(things(), {"core": sees(**CORE), "second": sees(**SECOND)})
    joins = {one: (join.to, join.port) for one, join in out.joins.items()}
    assert joins == {"gate": (INTERNET, ""), "core": ("gate", ""), "second": ("core", "40"), "ap": ("core", "8"), "nas": ("core", "25"), "printer": ("second", "5")}
    assert out.joins["core"].own_port == "46" and out.joins["second"].own_port == "1"
    assert out.centre == "core" and not out.ask and not out.unplaced and not out.hidden
    assert sorted(out.behind("core")) == ["ap", "nas", "printer", "second"]


def test_a_switch_that_keeps_no_list_still_gets_what_is_behind_it():
    """Only the core has a list. The second switch is the only switch on port 40, so the printer must be behind it."""
    out = work_out(things(), {"core": sees(**CORE)})
    assert (out.joins["printer"].to, out.joins["printer"].how) == ("second", "worked out") and not out.ask


def test_several_devices_on_one_port_mean_a_hidden_switch():
    """Three devices on port 30 and no switch or access point among them: Box Beacon asks what's there."""
    more = [Thing(f"tv{n}", f"TV {n}", "device", {mac(n)}) for n in (10, 11, 12)]
    out = work_out(things(*more), {"core": sees(**CORE, p30=[10, 11, 12])})
    ident = hidden_id("core", "30")
    assert out.hidden == {ident: ("core", "30")} and out.joins["tv10"].to == ident and out.joins[ident].to == "core"
    assert [(q["kind"], q["port"], q["count"]) for q in out.ask] == [("hidden", "30", 3)]
    fine = work_out(things(*more), {"core": sees(**CORE, p30=[10, 11, 12])}, fine={"core|30"})
    assert not fine.hidden and not fine.ask and fine.joins["tv10"].to == "core"


def test_a_switch_added_by_hand_takes_everything_on_its_port():
    """Someone says there's a simple switch on port 30. Everything there goes under it, and the question goes away."""
    more = [Thing("told:s-1", "Outdoor switch", "switch", ports=10), *(Thing(f"tv{n}", f"TV {n}", "device", {mac(n)}) for n in (10, 11))]
    out = work_out(things(*more), {"core": sees(**CORE, p30=[10, 11])}, {"told:s-1": "core"}, {"told:s-1": "30"})
    assert (out.joins["told:s-1"].to, out.joins["told:s-1"].port, out.joins["told:s-1"].how) == ("core", "30", "told")
    assert out.joins["tv10"].to == out.joins["tv11"].to == "told:s-1" and not out.ask
    # Even one device on that port goes under it.
    alone = work_out(things(more[0], more[1]), {"core": sees(**CORE, p30=[10])}, {"told:s-1": "core"}, {"told:s-1": "30"})
    assert alone.joins["tv10"].to == "told:s-1"


def test_two_switches_on_one_port_is_a_guess_and_a_question():
    """Neither keeps a list, so nobody can tell which comes first. The bigger one is the best guess."""
    more = [Thing("garage", "Garage", "switch", {mac(10)}, ports=5), Thing("tv", "TV", "device", {mac(11)})]
    seen = {"core": sees(p46=[1], p40=[3, 10, 11])}
    out = work_out(things(*more), seen)
    assert (out.joins["garage"].to, out.joins["garage"].how) == ("second", "guess")
    assert [(q["kind"], q["id"], q["to"]) for q in out.ask] == [("guess", "garage", "second")]
    settled = work_out(things(*more), seen, {"garage": "second"})
    assert settled.joins["garage"].how == "told" and not settled.ask


def test_phones_go_on_the_access_point_unifi_says():
    """The core sees a phone on the access point's port. UniFi says it's on the Wi-Fi, so it isn't a hidden switch."""
    more = [Thing("mac:a", "Phone", "device", {mac(10)}, behind="ap"), Thing("mac:b", "Tablet", "device", {mac(11)}, behind="ap"),
            Thing("ap2", "Landing", "wifi", {mac(12)}, behind="ap")]
    out = work_out(things(*more), {"core": sees(p46=[1], p8=[4, 10, 11, 12])})
    assert {out.joins[i].to for i in ("mac:a", "mac:b", "ap2")} == {"ap"} and out.joins["mac:a"].link == out.joins["ap2"].link == "wifi"
    assert out.joins["ap"].to == "core" and out.joins["ap"].port == "8" and not out.ask


def test_wired_devices_beside_an_access_point_mean_a_switch():
    """UniFi says the camera is on a cable, yet it shares a port with the access point: something is between them."""
    out = work_out(things(Thing("cam", "Camera", "device", {mac(10)}, behind="gate")), {"core": sees(p46=[1], p8=[4, 10])})
    assert out.ask[0]["kind"] == "hidden" and out.ask[0]["wifi"] and out.joins["ap"].to == out.joins["cam"].to == hidden_id("core", "8")


def test_virtual_machines_and_second_sockets_are_not_a_switch():
    """A NAS with two sockets and two virtual machines shows four addresses on one port."""
    more = [Thing("mac:1", "NAS socket 2", "device", {mac(5)[:-2] + "56"}, watched=False), Thing("ha", "Home Assistant", "device", {"52:54:00:12:34:56"}),
            Thing("mac:2", "", "device", {"02:42:ac:11:00:02"}, watched=False)]
    core = {**sees(**CORE), mac(5)[:-2] + "56": ("25", True), "52:54:00:12:34:56": ("25", True), "02:42:ac:11:00:02": ("25", True)}
    out = work_out(things(*more), {"core": core})
    assert out.joins["nas"].to == "core" and {out.joins[i].to for i in ("mac:1", "ha", "mac:2")} == {"nas"} and out.joins["ha"].link == "inside" and not out.ask


def test_a_pc_plugged_into_a_desk_phone():
    """Many desk phones have a socket for the PC beside them."""
    more = [Thing("phone", "Desk phone", "device", {mac(10)}, maker="Yealink"), Thing("pc", "PC", "device", {mac(11)})]
    out = work_out(things(*more), {"core": sees(p46=[1], p12=[10, 11])})
    assert out.joins["pc"].to == "phone" and out.joins["phone"].to == "core" and not out.ask


def test_what_a_person_says_wins():
    """The printer moves to wherever someone puts it."""
    out = work_out(things(), {"core": sees(**CORE)}, {"printer": "ap"})
    assert (out.joins["printer"].to, out.joins["printer"].how, out.joins["printer"].link) == ("ap", "told", "wifi")


def test_a_circle_is_broken():
    """Two people each say the other's switch comes first. The map still has to end somewhere."""
    out = work_out(things(), {}, {"core": "second", "second": "core"})
    at, steps = "second", 0
    while at in out.joins and steps < 10:
        at, steps = out.joins[at].to, steps + 1
    assert at == INTERNET


def test_without_a_gateway_the_busiest_switch_is_the_top():
    """No router that Box Beacon knows of. The switch that sees the most is the middle, and joins the internet."""
    office = [t for t in things() if t.kind != "gateway"]
    out = work_out(office, {"core": sees(p8=[4], p25=[5], p40=[3, 6]), "second": sees(p1=[2, 4, 5], p5=[6])})
    assert out.joins["core"].to == INTERNET and out.joins["second"].to == "core" and out.joins["printer"].to == "second"


def test_unifi_alone_is_enough():
    """No switch answers questions. UniFi's own switch says what's on it."""
    office = [Thing("gate", "Gateway", "gateway", {mac(1)}), Thing("usw", "UniFi switch", "switch", {mac(2)}, behind="gate"), Thing("ap", "AP", "wifi", {mac(3)}, behind="usw"),
              Thing("nas", "NAS", "device", {mac(4)}, behind="usw"), Thing("lost", "Something", "device", {mac(9)})]
    out = work_out(office, {})
    assert {i: j.to for i, j in out.joins.items()} == {"gate": INTERNET, "usw": "gate", "ap": "usw", "nas": "usw"} and out.unplaced == ["lost"]


def test_an_old_sighting_only_counts_when_there_is_nothing_newer():
    """The laptop was on the core's port 12 last week. Now the second switch sees it."""
    laptop = Thing("laptop", "Laptop", "device", {mac(10)})
    core = {**sees(**CORE), mac(10): ("12", False)}
    out = work_out(things(laptop), {"core": core, "second": {**sees(**SECOND), mac(10): ("3", True)}})
    assert (out.joins["laptop"].to, out.joins["laptop"].port) == ("second", "3")
    assert work_out(things(laptop), {"core": core}).joins["laptop"].port == "12"


def test_there_is_always_a_way_out():
    """Whatever people and switches say, however muddled, following the joins always ends at the internet, and the map can be drawn."""
    import random

    from app.web_layout import lay_out
    for seed in range(400):
        pick = random.Random(seed)
        office = [Thing(f"t{n}", f"Thing {n}", pick.choice(["gateway", "switch", "switch", "wifi", "device", "device"]), {mac(n + 1)}, ports=n) for n in range(pick.randint(1, 12))]
        ids = [t.id for t in office]
        for thing in office:
            thing.behind = pick.choice([*ids, "", ""])
        seen = {one: {mac(pick.randint(1, 14)): (str(pick.randint(1, 4)), pick.random() > .2) for _ in range(6)} for one in pick.sample(ids, pick.randint(0, len(ids)))}
        chosen = {one: pick.choice([i for i in ids if i != one]) for one in pick.sample(ids, len(ids) // 3) if len(ids) > 1}
        out = work_out(office, seen, chosen, {one: "2" for one in chosen if pick.random() > .5})
        for one in out.joins:
            at, steps = one, 0
            while at in out.joins and steps < 60:
                at, steps = out.joins[at].to, steps + 1
            assert at == INTERNET, (seed, one, out.joins)
        for narrow in (False, True):
            lay_out(out, {t.id: t.name for t in office}, {t.id for t in office if t.kind != "device"}, {}, set(ids), set(pick.sample(ids, len(ids) // 2)), narrow)


def test_names_never_cover_each_other_on_the_left():
    """With UniFi and no switch to ask, everything on a cable hangs off the gateway: its names go one under another, at nine o'clock."""
    from app.web_layout import _Web, overlap

    office = [Thing("gate", "Gateway", "gateway", {"00:00:00:00:00:01"})]
    office += [Thing(f"ap{n}", f"Floor {n} AP", "wifi", {f"00:00:00:00:01:{n:02x}"}, "gate") for n in range(4)]
    office += [Thing(f"pc{n}", f"Machine number {n}", "device", {f"00:00:00:00:02:{n:02x}"}, "gate") for n in range(12)]
    office += [Thing(f"x{n}", "", "device", {f"00:00:00:00:03:{n:02x}"}, "gate", watched=False) for n in range(20)]
    office += [Thing(f"phone{n}", "", "device", {f"00:00:00:00:04:{n:02x}"}, f"ap{n % 4}", watched=False) for n in range(30)]
    web = _Web(work_out(office, {}), {t.id: t.name for t in office}, {t.id for t in office if t.kind != "device"}, {}, {f"pc{n}" for n in range(12)}, set(), False)
    web.draw()
    web.name_them()
    named = [web.spots[f"pc{n}"] for n in range(12)]
    assert all(s.kind == "leaf" and s.x < 0 and s.anchor == "end" for s in named), "each is on the left, with its name reading towards the left"
    assert abs(sum(s.y for s in named)) < 12, "as many above the middle as below"
    boxes = [box for s in named for n, (anchor, x, y, box) in enumerate(web.choices(s)) if (anchor, x, y) == (s.anchor, s.word_x, s.word_y)]
    assert len(boxes) == 12 and not any(overlap(a, b) for n, a in enumerate(boxes) for b in boxes[n + 1:])


def test_the_circle_is_shared_out_without_overlaps():
    """Whatever the slices, each starts after the one before ends, and the named things are as near nine o'clock as they can be."""
    from app.web_layout import _Web

    slices = _Web.round_the_clock([("a", 40.0), ("b", 30.0), ("c", 50.0)], 15, 80)
    assert next((start + end) / 2 for one, start, end in slices if one == "leaves") == 270
    crowded = _Web.round_the_clock([("a", 100.0), ("b", 100.0)], 15, 120)
    for answer in (slices, crowded):
        assert answer[0][1] >= 15 and answer[-1][2] <= 345.001
        assert all(after[1] >= before[2] - .001 for before, after in zip(answer, answer[1:], strict=False))
    assert [one for one, _, _ in _Web.round_the_clock([("a", 40.0), ("b", 30.0)], 15, 0)] == ["a", "b"]


# ------------------------------------------------------------------ a big, busy network
def busy(plugs=40):
    """A gateway, a main switch with a NAS and servers on it, five access points, and dozens of plugs and phones on Wi-Fi."""
    office = [Thing("gate", "Gateway", "gateway", {mac(1)}), Thing("core", "Core", "switch", {mac(2)}, behind="gate", ports=48)]
    office += [Thing(f"ap{n}", f"Floor {n} access point", "wifi", {f"04:00:00:00:01:{n:02x}"}, behind="core") for n in range(5)]
    office += [Thing(f"srv{n}", f"Server number {n}", "device", {f"04:00:00:00:02:{n:02x}"}, behind="core") for n in range(6)]
    office += [Thing("host", "Docker host", "device", {"04:00:00:00:03:01"}, behind="core")]
    office += [Thing(f"box{n}", f"container-{n}", "container", on="host", watched=False) for n in range(8)]
    office += [Thing(f"plug{n}", f"Meross smart plug {n}", "device", {f"04:00:00:00:05:{n:02x}"}, behind=f"ap{n % 5}") for n in range(plugs)]
    office += [Thing(f"phone{n}", "", "device", {f"04:00:00:00:06:{n:02x}"}, behind=f"ap{n % 5}", watched=False) for n in range(40)]
    return office


def drawn(office, watched, narrow=False):
    """The layout of an office, by id."""
    from app.web_layout import lay_out
    out = work_out(office, {})
    picture = lay_out(out, {t.id: t.name for t in office}, {t.id for t in office if t.kind in ("gateway", "switch", "wifi")}, {}, watched, watched, narrow)
    return {s["id"]: s for s in picture["spots"]}, picture


def test_dozens_of_plugs_are_dots_and_servers_keep_their_names():
    office = busy()
    spots, _ = drawn(office, {t.id for t in office if t.id.startswith(("srv", "host", "core", "gate", "ap"))})
    assert {spots[f"plug{n}"]["kind"] for n in range(40)} == {"dot"} and not any(spots[f"plug{n}"]["words"] for n in range(40))
    assert {spots[f"srv{n}"]["kind"] for n in range(6)} == {"leaf"} and all(spots[f"srv{n}"]["words"] for n in range(6))
    assert spots["host"]["kind"] not in ("dot", "leaf"), "a machine with containers on it has room for them round it"
    assert all(spots[f"box{n}"]["kind"] == "dot" for n in range(8))


def test_nothing_sits_on_top_of_anything_else():
    office = busy(60)
    spots, _ = drawn(office, {t.id for t in office if t.watched})
    placed = list(spots.values())
    for n, one in enumerate(placed):
        for other in placed[n + 1:]:
            apart = ((one["x"] - other["x"]) ** 2 + (one["y"] - other["y"]) ** 2) ** .5
            assert apart >= 11, (one["id"], other["id"], apart)


def test_on_a_phone_machines_arent_circles():
    office = busy()
    spots, _ = drawn(office, {t.id for t in office if t.watched}, narrow=True)
    assert set(spots) <= {INTERNET, "gate", "core", *(f"ap{n}" for n in range(5))}


def test_long_names_are_cut_at_a_sensible_place():
    from app.web_layout import cut_short, in_lines
    assert cut_short("Workshop", 20) == "Workshop" and cut_short("Meross smart plug 0a:11 - upstairs", 20) == "Meross smart plug 0…"
    assert in_lines("Office switch", 20) == ["Office switch"] and in_lines("Warehouse-Main-Switch-Two", 16) == ["Warehouse-Main-", "Switch-Two"]
    assert in_lines("The very long name of a thing nobody needs", 14)[1].endswith("…") and all(len(line) <= 14 for line in in_lines("The very long name of a thing nobody needs", 14))
