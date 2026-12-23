"""
Tests for app/scan.py - finding devices and guessing what they are.

No real network is scanned: a stand-in says which addresses answer.
"""

import asyncio
import sqlite3

import pytest

from app.scan import MAKERS, REFUSED, NetworkScan, arp_table, check_networks, guess, made_up, maker_of, tidy_mac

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
    ("Receptions-iPad", "f0:18:98:11:22:33", set(), "mobile"), ("", "00:80:77:11:22:33", {80}, "printer"),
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
