"""
Tests for app/collectors/unifi.py - what's connected to what - and for how app/main.py uses it.

No real UniFi is contacted: a stand-in answers in the shapes UniFi's own API documents.
"""

import asyncio

import httpx
import pytest

from app.collectors.unifi import UniFiCollector
from app.config import DEFAULTS

GATEWAY, SWITCH, AP = ({"id": f"id-{n}", "name": name, "macAddress": f"aa:bb:cc:00:00:0{n}", "state": "ONLINE", "ipAddress": f"192.168.1.{n}"}
                       for n, name in ((1, "Gateway"), (2, "Core switch"), (3, "Office AP")))


class FakeUniFi:
    """A gateway, a switch on it and an access point on the switch, with 230 things connected."""

    def __init__(self):
        self.asked, self.down, self.old = [], False, False

    def handle(self, request):
        """Answer one request."""
        path, query = request.url.path.removeprefix("/proxy/network/integration/v1"), request.url.params
        self.asked.append(path)
        if path == "/sites":
            return httpx.Response(200, json={"data": [{"id": "s1", "name": "Default", "internalReference": "default"}]})
        if path == "/sites/s1/devices":
            return httpx.Response(200, json={"data": [GATEWAY, SWITCH, AP]})
        if path.endswith("/statistics/latest"):
            return httpx.Response(200, json={"cpuUtilizationPct": 5})
        if path == "/sites/s1/clients":
            start, most = int(query.get("offset") or 0), int(query["limit"])
            everyone = [{"name": f"Client {n}", "macAddress": f"02:00:00:00:00:{n:02x}", "ipAddress": f"192.168.1.{n}", "uplinkDeviceId": "id-3" if n % 2 else "id-2"}
                        for n in range(10, 240)]
            return httpx.Response(200, json={"totalCount": 230, "data": [] if self.down else everyone[start:start + most]})
        if self.old:
            return httpx.Response(404)
        links = {} if self.down else {"id-2": "id-1", "id-3": "id-2"}
        device = path.rpartition("/")[2]
        return httpx.Response(200, json={"id": device, "uplink": {"deviceId": links[device]} if device in links else {}})


@pytest.fixture
def unifi():
    """A collector wired to the stand-in."""
    fake = FakeUniFi()
    collector = UniFiCollector({"name": "UniFi", "url": "https://192.168.1.1", "api_key": "k"}, DEFAULTS)
    collector.client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handle))
    return collector, fake


def test_what_is_connected_to_what(unifi):
    collector, _ = unifi
    site, gateway, switch, ap = asyncio.run(collector.collect())
    assert gateway.behind == "" and switch.behind == gateway.id and ap.behind == switch.id
    assert len(collector.neighbours) == 230  # both pages of the list
    assert collector.neighbours[0] == {"ip": "192.168.1.10", "mac": "02:00:00:00:00:0a", "name": "Client 10", "behind": switch.id}


def test_links_are_remembered_and_not_asked_for_every_minute(unifi):
    collector, fake = unifi
    asyncio.run(collector.collect())
    asked = len([p for p in fake.asked if p.endswith("/id-2")])
    asyncio.run(collector.collect())
    assert len([p for p in fake.asked if p.endswith("/id-2")]) == asked == 1
    fake.down, collector.links_at = True, 0.0  # the switch has failed: UniFi no longer says where things were
    *_, switch, ap = asyncio.run(collector.collect())
    assert ap.behind == switch.id


def test_a_version_of_unifi_without_links_still_works(unifi):
    collector, fake = unifi
    fake.old = True
    assert [d.behind for d in asyncio.run(collector.collect())] == ["", "", "", ""]


def test_the_classic_api_knows_too():
    def handle(request):
        """The older API, which signs in with a username."""
        path = request.url.path
        if "login" in path:
            return httpx.Response(200)
        data = {"stat/device": [{"mac": "AA:BB:CC:00:00:02", "name": "Core switch", "state": 1},
                                {"mac": "aa:bb:cc:00:00:03", "name": "Office AP", "state": 1, "uplink": {"uplink_mac": "aa:bb:cc:00:00:02"}}],
                "stat/sta": [{"mac": "02:00:00:00:00:0a", "ip": "192.168.1.10", "hostname": "files", "is_wired": True, "sw_mac": "aa:bb:cc:00:00:02"}],
                "rest/networkconf": [{"name": "Office", "purpose": "corporate", "ip_subnet": "192.168.1.1/24"}, {"name": "Internet", "purpose": "wan", "ip_subnet": "203.0.113.2/30"},
                                     {"name": "Home workers", "purpose": "remote-user-vpn", "ip_subnet": "10.8.0.1/24"}, {"name": "Old", "purpose": "corporate", "ip_subnet": "192.168.7.1/24", "enabled": False}]}
        return httpx.Response(200, json={"data": next((v for k, v in data.items() if path.endswith(k)), [])})
    collector = UniFiCollector({"name": "UniFi", "url": "https://192.168.1.1", "username": "u", "password": "p"}, DEFAULTS)
    collector.client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    *_, switch, ap = asyncio.run(collector.collect())
    assert ap.behind == switch.id and collector.neighbours[0]["behind"] == switch.id
    assert collector.networks == [{"network": "192.168.1.1/24", "name": "Office"}]  # not the internet, a VPN, or one that's switched off


def test_which_networks_there_are(unifi):
    """New devices can offer to look at them all."""
    collector, fake = unifi
    plain = fake.handle
    office, cameras = {"id": "n1", "name": "Office", "enabled": True}, {"id": "n2", "name": "Cameras", "enabled": True}
    more = {"n1": {**office, "ipv4Configuration": {"hostIpAddress": "192.168.1.1", "prefixLength": 24}}, "n2": {**cameras, "ipv4Configuration": {"hostIpAddress": "192.168.2.1", "prefixLength": 24}},
            "n4": {"name": "No addresses"}}

    def handle(request):
        """The same UniFi, which also has networks. One is switched off, and one has no addresses."""
        path = request.url.path.removeprefix("/proxy/network/integration/v1")
        if path == "/sites/s1/networks":
            return httpx.Response(200, json={"data": [office, cameras, {"id": "n3", "name": "Old", "enabled": False}, {"id": "n4", "enabled": True}]})
        return httpx.Response(200, json=more[path.rpartition("/")[2]]) if path.startswith("/sites/s1/networks/") else plain(request)
    collector.client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    asyncio.run(collector.collect())
    assert collector.networks == [{"network": "192.168.1.1/24", "name": "Office"}, {"network": "192.168.2.1/24", "name": "Cameras"}]


def test_an_older_unifi_that_cant_list_its_networks_still_works(unifi):
    collector, _ = unifi
    assert len(asyncio.run(collector.collect())) == 4 and collector.networks == []


def test_the_ports_of_unifi_switches_are_shown():
    """Both ways of signing in to UniFi say which ports are in use, each in its own words."""
    from app.collectors.unifi import ports_from_api, ports_from_table
    newer = {"interfaces": {"ports": [{"idx": 1, "state": "UP", "connector": "RJ45", "maxSpeedMbps": 2500, "speedMbps": 1000, "poe": {"enabled": True, "state": "UP"}},
                                      {"idx": 2, "state": "DOWN", "connector": "SFPPLUS", "speedMbps": 10000}, "odd"]}}
    older = [{"port_idx": 1, "name": "Port 1", "up": True, "speed": 1000, "poe_power": "4.2", "media": "GE"}, {"port_idx": 2, "name": "To the shed", "up": False, "speed": 0, "poe_power": "0.00", "media": "SFP+"}, {"name": "no number"}]
    one, two = {"number": "1", "up": True, "speed": 1000, "power": True, "fibre": False, "note": ""}, {"number": "2", "up": False, "speed": 0, "power": False, "fibre": True, "note": ""}
    assert ports_from_api(newer) == [one, two] and ports_from_table(older) == [one, {**two, "note": "To the shed"}]
    assert ports_from_api({}) == ports_from_api({"interfaces": None}) == ports_from_table(None) == []


def test_an_agent_is_placed_behind_its_switch(client, auth):
    from app import main
    from app.models import Check, Device, Status

    switch = Device(id="unifi:unifi:sw", name="Core switch", category="network", source="unifi:unifi", checks=[Check("Connection", Status.OK, "Online")])
    server = Device(id="agent:srv", name="Server", category="servers", source="agent", info={"IP": "192.168.1.10"}, checks=[Check("Agent", Status.OK, "Reporting")])
    main.store.devices.update({switch.id: switch, server.id: server})
    try:
        main.learn_from([{"ip": "192.168.1.10", "mac": "", "name": "files", "behind": switch.id}], [])
        main.learn_from([{"ip": "192.168.1.10", "mac": "", "name": "files", "behind": ""}], [])  # gone from UniFi's list: still remembered
        main.network.changed()
        assert main.network.connected_through("agent:srv") == switch.id
        shown = {d["id"]: d for d in client.get("/api/state", headers=auth).json()["devices"]}
        assert shown["agent:srv"]["behind"] == shown["agent:srv"]["link_found"] == switch.id
        main.settings.set_behind("agent:srv", "", set())
        main.store.devices.pop(switch.id)
        main.network.changed()
        assert main.network.connected_through("agent:srv") == ""  # the switch isn't watched any more
    finally:
        main.store.devices.pop("agent:srv", None)
        main.store.devices.pop(switch.id, None)
        main.wired_to.clear()
        main.network.changed()
