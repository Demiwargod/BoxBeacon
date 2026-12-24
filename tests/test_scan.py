"""
Tests for app/scan.py - finding devices and guessing what they are.

No real network is scanned: a stand-in says which addresses answer.
"""

import asyncio
import sqlite3

import pytest

from app.scan import KINDS, MAKERS, REFUSED, NetworkScan, about, arp_table, check_networks, group_of, guess, made_up, maker_of, real_name, stand_in, tidy_mac

NOW = 1_800_000_000.0


def test_the_maker_list_is_there_and_right():
    assert len(MAKERS) > 5000
    assert maker_of("b8:27:eb:00:00:01") == "Raspberry Pi"
    assert maker_of("") == "" and maker_of("12:34:56:78:9a:bc") == ""


@pytest.mark.parametrize("given, tidy", [("B8-27-EB-11-22-33", "b8:27:eb:11:22:33"), ("b827.eb11.2233", "b8:27:eb:11:22:33"),
                                         ("00:00:00:00:00:00", ""), ("nonsense", ""), (None, "")])
def test_hardware_addresses_in_any_form(given, tidy):
    assert tidy_mac(given) == tidy


def test_phones_with_random_addresses():
    assert made_up("a2:11:22:33:44:55") and not made_up("b8:27:eb:11:22:33")


@pytest.mark.parametrize("name, mac, ports, kind", [
    ("Design-iMac.lan", "", set(), "mac"), ("DESKTOP-4T7K", "", {445}, "windows"), ("", "b8:27:eb:11:22:33", {22}, "pi"),
    ("Receptions-iPad", "f0:18:98:11:22:33", set(), "tablet"), ("", "00:80:77:11:22:33", {80}, "printer"),
    ("", "", {9100}, "printer"), ("", "", {3389}, "windows"), ("", "", {22}, "linux"), ("", "", set(), "unknown")])
def test_what_it_probably_is(name, mac, ports, kind):
    assert guess(name, mac, ports) == kind


@pytest.mark.parametrize("typed, networks", [("192.168.1.0/24", ["192.168.1.0/24"]), ("192.168.1.50", ["192.168.1.0/24"]),
                                             ("10.0.0.0/24, 10.0.1.0/24", ["10.0.0.0/24", "10.0.1.0/24"])])
def test_networks_people_type(typed, networks):
    assert check_networks(typed) == networks


@pytest.mark.parametrize("typed", ["", "8.8.8.0/24", "10.0.0.0/8", "127.0.0.1", "fe80::/64", "169.254.0.0/24", "rubbish; rm -rf /"])
def test_only_your_own_networks_can_be_scanned(typed):
    with pytest.raises(ValueError):
        check_networks(typed)


@pytest.fixture
def scan():
    here = {"192.168.1.1": {443}, "192.168.1.33": {9100}, "192.168.1.52": set()}

    async def knocker(address):
        return here.get(address)

    found = NetworkScan(sqlite3.connect(":memory:"), lambda: {"auto": False, "networks": ["192.168.1.0/24"]}, knocker,
                        lambda address: {"192.168.1.52": "design-imac.lan"}.get(address, ""))
    found.here = here
    return found


def names(view):
    return {item["address"]: item["kind"] for item in view["new"]}


def test_lists_what_isnt_watched(scan):
    assert asyncio.run(scan.scan(NOW)) == 3
    assert names(scan.view(set(), set())) == {"192.168.1.1": "unknown", "192.168.1.33": "printer", "192.168.1.52": "mac"}
    assert names(scan.view({"192.168.1.1"}, set())) == {"192.168.1.33": "printer", "192.168.1.52": "mac"}


@pytest.mark.parametrize("answer", [{REFUSED}, {80, 443}])
def test_a_firewall_that_answers_for_everyone_doesnt_fill_the_list(scan, answer):
    for last in range(1, 255):
        scan.here.setdefault(f"192.168.1.{last}", set(answer))
    assert asyncio.run(scan.scan(NOW)) == 3
    assert len(names(scan.view(set(), set()))) == 3 and "firewall" in scan.problem


def test_a_firewall_that_answers_in_two_ways(scan):
    for last in range(1, 255):
        scan.here.setdefault(f"192.168.1.{last}", {80, 443} if last % 2 else {80})
    asyncio.run(scan.scan(NOW))
    assert len(names(scan.view(set(), set()))) == 3 and "firewall" in scan.problem


def test_a_few_that_only_turn_us_away_are_listed(scan):
    scan.here["192.168.1.60"] = {REFUSED}
    asyncio.run(scan.scan(NOW))
    assert names(scan.view(set(), set()))["192.168.1.60"] == "unknown" and scan.problem == ""


def test_agents_tell_it_hardware_addresses(scan):
    scan.learn([{"ip": "192.168.1.33", "mac": "00:80:77:11:22:33"}, {"ip": "8.8.8.8", "mac": "00:80:77:11:22:33"}, "junk", {"ip": "x"}])
    asyncio.run(scan.scan(NOW))
    printer = next(i for i in scan.view(set(), set())["new"] if i["address"] == "192.168.1.33")
    assert printer["maker"] == "Brother" and "8.8.8.8" not in scan.macs
    assert "192.168.1.33" not in names(scan.view(set(), {"00:80:77:11:22:33"}))  # watched, at another address


def test_ignoring_lasts_until_the_address_belongs_to_something_else(scan):
    scan.learn([{"ip": "192.168.1.33", "mac": "00:80:77:11:22:33"}])
    asyncio.run(scan.scan(NOW))
    scan.ignore("192.168.1.33", True)
    asyncio.run(scan.scan(NOW + 3600))
    assert [i["address"] for i in scan.view(set(), set())["ignored"]] == ["192.168.1.33"]
    scan.learn([{"ip": "192.168.1.33", "mac": "b8:27:eb:11:22:33"}])
    asyncio.run(scan.scan(NOW + 7200))
    assert "192.168.1.33" in names(scan.view(set(), set()))
    with pytest.raises(KeyError):
        scan.ignore("192.168.1.99", True)


def test_things_not_seen_for_a_month_are_forgotten(scan):
    asyncio.run(scan.scan(NOW))
    scan.here.pop("192.168.1.33")
    asyncio.run(scan.scan(NOW + 31 * 86400))
    assert "192.168.1.33" not in names(scan.view(set(), set()))


def test_reads_linuxs_own_list(tmp_path):
    (tmp_path / "arp").write_text("IP address  HW type  Flags  HW address  Mask  Device\n"
                                  "192.168.1.33  0x1  0x2  00:80:77:11:22:33  *  eth0\n192.168.1.44  0x1  0x0  00:00:00:00:00:00  *  eth0\n")
    assert arp_table(str(tmp_path / "arp")) == [{"ip": "192.168.1.33", "mac": "00:80:77:11:22:33"}]


# ------------------------------------------------------------------ working things out, so nobody has to type them in
def test_a_hardware_address_isnt_a_name():
    """UniFi gives anything without a name its hardware address, which tells people nothing."""
    assert real_name("bc:cf:4f:00:00:01", "bc:cf:4f:00:00:01") == real_name("BC-CF-4F-00-00-01", "") == real_name("bccf4f000001", "bc:cf:4f:00:00:01") == real_name(None, "") == ""
    assert real_name(" Front desk ", "bc:cf:4f:00:00:01") == "Front desk"


@pytest.mark.parametrize("kind, maker, called, group", [
    ("camera", "Hikvision", "Hikvision camera 0b:01", "Hikvision cameras"), ("plug", "Meross", "Meross smart plug 0b:01", "Meross smart plugs"), ("tv", "LG", "LG TV or screen 0b:01", "LG TVs and screens"),
    ("printer3d", "Creality", "Creality 3D printer 0b:01", "Creality 3D printers"), ("mac", "Apple", "Apple Mac 0b:01", "Apple Macs"), ("pi", "Raspberry Pi", "Raspberry Pi 0b:01", "Raspberry Pis"),
    ("mobile", "", "Phone or tablet 0b:01", "Phones and tablets"), ("unknown", "Sagemcom", "Sagemcom device 0b:01", "Sagemcom devices"), ("unknown", "", "Unnamed device 0b:01", "Not recognised")])
def test_what_to_call_something_without_a_name(kind, maker, called, group):
    assert stand_in(kind, maker, "00:80:77:0a:0b:01") == called and group_of(kind, maker) == group


def test_everything_that_can_be_worked_out():
    plug = about("Meross Smart Plug 0a:11", "48:e1:e9:00:0a:11", "192.168.1.70")
    assert (plug["kind"], plug["suggested"], plug["maker"], plug["group"], plug["named"], plug["steps"]) == ("plug", "plug", "Meross", "Meross smart plugs", True, "watch")
    camera = about("ec:71:db:00:0a:12", "ec:71:db:00:0a:12", "192.168.1.71")
    assert (camera["name"], camera["kind"], camera["named"]) == ("Reolink camera 0a:12", "camera", False)
    phone = about("", "a2:11:22:33:44:55", "192.168.1.72")
    assert (phone["name"], phone["suggested"], phone["private"], phone["maker"]) == ("Phone or tablet 44:55", "mobile", True, "")
    switch = about("Office-Switch", "", "192.168.1.73")
    assert (switch["kind"], switch["suggested"]) == ("network", "switch")
    assert about("Hall AP", "", "192.168.1.74")["suggested"] == "wifi"
    assert about("", "", "192.168.1.75")["name"] == "Unnamed device 192.168.1.75"
    # What the ports said last time still counts for things whose maker says nothing.
    assert about("", "", "192.168.1.76", stored="windows")["steps"] == "windows" and about("", "", "192.168.1.76", stored="nonsense")["kind"] == "unknown"


def test_a_printer_goes_by_its_make_and_model():
    """A name it made up from its own hardware address says nothing. One that somebody gave it does."""
    found = about("BRW008077AABBCC", "00:80:77:aa:bb:cc", "192.168.1.30", model="Brother HL-L2350DW")
    assert (found["name"], found["kind"], found["maker"], found["group"], found["model"]) == ("Brother HL-L2350DW", "printer", "Brother", "Brother printers", "Brother HL-L2350DW")
    assert about("Front office", "00:80:77:aa:bb:cc", "192.168.1.30", model="Brother HL-L2350DW")["name"] == "Front office"
    assert about("", "", "192.168.1.31", stored="printer")["group"] == "Printers"


def test_every_kind_reads_well():
    for kind, (one, _, _, many) in KINDS.items():
        assert one[0].isupper() or one[0].isdigit() or kind == "tv", kind
        assert group_of(kind, "Acme").startswith("Acme ") and "  " not in stand_in(kind, "Acme", "00:80:77:0a:0b:01"), kind
        assert many


def test_printers_that_answer_are_asked_what_they_are():
    asked = []

    async def model(address):
        """What the printer says."""
        asked.append(address)
        return "Epson ET-2850" if address.endswith(".33") else ""

    async def knocker(address):
        """Three things: a printer, something else that prints and won't say, and a web page."""
        return {"192.168.1.33": {631}, "192.168.1.34": {9100, 80}, "192.168.1.35": {80}}.get(address)

    db = sqlite3.connect(":memory:")
    scan = NetworkScan(db, lambda: {"auto": False, "networks": ["192.168.1.0/24"]}, knocker, lambda address: "", model)
    asyncio.run(scan.scan(NOW))
    shown = {i["address"]: i for i in scan.view(set(), set())["new"]}
    assert asked == ["192.168.1.33", "192.168.1.34"]
    assert (shown["192.168.1.33"]["name"], shown["192.168.1.33"]["model"], shown["192.168.1.33"]["maker"]) == ("Epson ET-2850", "Epson ET-2850", "Epson")
    assert shown["192.168.1.34"]["kind"] == "printer" and shown["192.168.1.35"]["kind"] == "unknown"
    again = NetworkScan(db, scan.get_settings, knocker, lambda address: "", model)  # after a restart it still knows
    assert again.models == {"192.168.1.33": "Epson ET-2850"}


# ------------------------------------------------------------------ several networks
def test_several_networks_at_once():
    assert check_networks("192.168.1.0/23, 192.168.4.0/24") == ["192.168.0.0/23", "192.168.4.0/24"]
    assert check_networks("192.168.1.0/24;192.168.4.0/24 192.168.5.0/24\n10.0.0.0/24") == ["192.168.1.0/24", "192.168.4.0/24", "192.168.5.0/24", "10.0.0.0/24"]
    assert check_networks("192.168.1.0/24, 192.168.1.7") == ["192.168.1.0/24"]  # the same one twice
    assert len(check_networks(", ".join(f"10.0.{n}.0/24" for n in range(16)))) == 16
    with pytest.raises(ValueError, match="sixteen"):
        check_networks(", ".join(f"10.0.{n}.0/24" for n in range(17)))


def test_unifi_says_which_networks_arent_being_looked_at(scan):
    here = [{"ip": f"192.168.4.{n}", "mac": f"00:80:77:00:04:{n:02x}"} for n in range(10, 13)] + [{"ip": "192.168.1.9", "mac": "00:80:77:00:01:09"}, {"ip": "10.9.9.9", "mac": "00:80:77:00:09:09"}]
    scan.learn(here, unifi=True)
    scan.learn_networks([{"network": "192.168.4.1/24", "name": "Cameras"}, {"network": "192.168.1.1/24", "name": "Office"}, {"network": "192.168.7.1/24", "name": "Empty"},
                         {"network": "rubbish"}, {}, {"network": "8.8.8.0/24", "name": "Not ours"}, {"network": "10.0.0.0/8", "name": "Far too big"}])
    assert scan.not_scanned() == [{"network": "10.9.9.0/24", "name": "", "count": 1}, {"network": "192.168.4.0/24", "name": "Cameras", "count": 3}]
    scan.get_settings = lambda: {"auto": False, "networks": ["192.168.1.0/24", "192.168.4.0/24", "10.9.0.0/22"]}
    assert [one["network"] for one in scan.not_scanned()] == ["10.9.9.0/24"]


# ------------------------------------------------------------------ things that move to another address
def test_where_something_is_now(scan):
    plug = "48:e1:e9:00:0a:11"
    assert scan.where_now(plug, "192.168.1.70") == "192.168.1.70"      # nobody can say, so it stays
    scan.answered, scan.macs = {"192.168.1.88"}, {"192.168.1.88": plug}
    assert scan.where_now(plug, "192.168.1.70") == "192.168.1.88"      # the last scan found it at another address
    scan.answered.add("192.168.1.70")
    assert scan.where_now(plug, "192.168.1.70") == "192.168.1.70"      # something still answers at the old one
    scan.learn([{"ip": "192.168.1.90", "mac": plug}], unifi=True)
    assert scan.where_now(plug, "192.168.1.70") == "192.168.1.90"      # UniFi knows best


# ------------------------------------------------------------------ a NAS with several sockets
def sockets(scan, *rows):
    """Put things that were found straight into the list: (address, hardware address, name)."""
    for address, mac, name in rows:
        scan.db.execute("INSERT INTO found VALUES (?,?,?,'','unknown',?,?,0)", (address, mac, name, NOW, NOW))
        scan.macs[address] = mac


NAS = [("192.168.1.20", "24:5e:be:00:0d:01", "Studio-NAS1"), ("192.168.1.21", "24:5e:be:00:0d:02", "Studio-NAS1 0d:02"), ("192.168.1.22", "24:5e:be:77:0d:09", "studio-nas1 0d:09"),
       ("192.168.1.30", "24:5e:be:00:0f:01", ""), ("192.168.1.31", "24:5e:be:00:0f:02", "")]


def test_a_nas_with_several_sockets_is_one_line(scan):
    sockets(scan, *NAS)
    shown = scan.view(set(), set())["new"]
    assert [(i["name"], i["address"], i["also"]) for i in shown] == [("Studio-NAS1", "192.168.1.20", ["192.168.1.21", "192.168.1.22"]), ("QNAP NAS 0f:01", "192.168.1.30", ["192.168.1.31"])]


def test_the_other_sockets_of_a_nas_thats_watched_arent_new(scan):
    sockets(scan, *NAS)
    assert [i["address"] for i in scan.view({"192.168.1.20"}, {"24:5e:be:00:0d:01"}, {"studio-nas1"})["new"]] == ["192.168.1.30"]
    assert [i["address"] for i in scan.view({"192.168.1.30"}, {"24:5e:be:00:0f:01"})["new"]] == ["192.168.1.20"]


def test_only_storage_is_put_together(scan):
    """Two plugs, numbered one after another when they were made, are still two plugs."""
    sockets(scan, ("192.168.1.40", "48:e1:e9:00:0d:01", "Meross Smart Plug"), ("192.168.1.41", "48:e1:e9:00:0d:02", "Meross Smart Plug 0d:02"))
    assert len(scan.view(set(), set(), {"meross smart plug"})["new"]) == 2
