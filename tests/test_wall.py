"""
Tests for app/wall.py - the wall screen for TVs.

The wall screen is the one page without a login, so these tests check every
wall around it: it is off until switched on, it lives on its own port, it only
answers the local network and never Cloudflare, its address has a secret part
that can be replaced, and it shows names and colours only.
"""

import socket

import httpx
import pytest
from fastapi.testclient import TestClient

from app.wall import Screens, build_wall_app, describe_browser, from_local_network, secret_matches, wall_view

ON_SITE = ("192.168.1.40", 50000)  # a TV on the local network

SAMPLE_STATE = {
    "title": "Box Beacon", "version": "0.0.0", "generated": 1.0, "refresh_seconds": 15,
    "timing": {"amber_hours": 1, "purple_hours": 8}, "stages": {"ok": 1, "down": 1},
    "user": {"name": "admin", "via": "password"},
    "areas": [{"key": "network", "label": "Network", "icon": "switch", "count": 2, "worst": "down",
               "types": [{"key": "switch"}], "history": [0, 5], "uptime": 50.0}],
    "devices": [
        {"id": "unifi:unifi:aa-bb-cc-dd-ee-ff", "name": "Office switch", "type": "switch", "type_label": "Switches",
         "area": "network", "stage": "down", "since": 100.0, "scale": 2, "down": True,
         "summary": "Connection – Offline", "info": {"IP": "192.168.1.2", "MAC": "aa:bb:cc:dd:ee:ff"},
         "checks": [{"name": "Connection"}], "notes": ["secret note"], "gauges": [], "source": "unifi:unifi"},
    ],
}


def wall_client(secret="s3cret-part", client=ON_SITE):
    """A test browser for the wall port alone, with a fixed secret and the sample state."""
    app = build_wall_app(lambda: secret, lambda: wall_view(SAMPLE_STATE), Screens())
    return TestClient(app, client=client)


# ------------------------------------------------------------------ who may look
@pytest.mark.parametrize("address, allowed", [
    ("192.168.1.20", True), ("10.0.0.5", True), ("172.20.1.1", True), ("fd00::1", True),
    ("8.8.8.8", False), ("1.1.1.1", False), ("2a00:1450::1", False),
    ("127.0.0.1", False), ("::1", False), ("testclient", False), ("", False),
])
def test_only_the_local_network_is_let_in(address, allowed):
    assert from_local_network(address, {}) is allowed


def test_anything_through_cloudflare_is_refused_even_from_inside():
    # A tunnel running on the same machine looks like it's on site; its headers give it away.
    assert from_local_network("172.18.0.3", {"Cf-Ray": "8f1a"}) is False
    assert from_local_network("192.168.1.20", {"cf-connecting-ip": "203.0.113.9"}) is False


def test_secret_must_match_exactly():
    assert secret_matches("abc", "abc")
    assert not secret_matches("abd", "abc")
    assert not secret_matches("", "")  # off: no address works


# ------------------------------------------------------------------ the wall port
def test_wall_page_opens_with_the_right_address_on_site():
    with wall_client() as wall:
        assert wall.get("/wall/s3cret-part", follow_redirects=False).headers["location"] == "/wall/s3cret-part/"
        page = wall.get("/wall/s3cret-part/")
        assert page.status_code == 200
        assert "wall.js" in page.text
        assert page.headers["cache-control"] == "no-store"
        assert page.headers["referrer-policy"] == "no-referrer"
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        assert wall.get("/wall/s3cret-part/wall.js").status_code == 200
        assert wall.get("/wall/s3cret-part/circle.js").status_code == 200
        assert wall.get("/wall/s3cret-part/logo.svg").status_code == 200


def test_wrong_address_or_off_finds_nothing():
    with wall_client() as wall:
        assert wall.get("/wall/wrong").status_code == 404
        assert wall.get("/wall/wrong/state").status_code == 404
        assert wall.get("/wall/s3cret-part/settings.json").status_code == 404
        assert wall.get("/api/state").status_code == 404  # the dashboard's data is not on this port
    with wall_client(secret="") as wall:  # switched off
        assert wall.get("/wall/s3cret-part").status_code == 404


def test_outside_and_cloudflare_get_the_away_page():
    with wall_client(client=("81.2.69.142", 50000)) as wall:
        answer = wall.get("/wall/s3cret-part/state")
        assert answer.status_code == 403
        assert "only works on site" in answer.text
    with wall_client() as wall:
        assert wall.get("/wall/s3cret-part/state", headers={"Cf-Ray": "1"}).status_code == 403


def test_wall_shows_names_and_colours_only():
    with wall_client() as wall:
        view = wall.get("/wall/s3cret-part/state").json()
    device = view["devices"][0]
    assert set(device) == {"key", "name", "type", "type_label", "area", "stage", "since", "scale"}
    assert device["name"] == "Office switch" and device["stage"] == "down"
    text = str(view)
    for private in ("192.168.1.2", "aa-bb-cc", "aa:bb:cc", "Offline", "secret note", "admin", "unifi"):
        assert private not in text
    assert "types" not in view["areas"][0]


def test_screens_are_remembered_for_settings():
    screens = Screens()
    app = build_wall_app(lambda: "x", lambda: wall_view(SAMPLE_STATE), screens)
    with TestClient(app, client=ON_SITE) as wall:
        wall.get("/wall/x/", headers={"User-Agent": "Mozilla/5.0 (Linux; Android 9; AFTMM) Silk"})
    assert [(s["address"], s["browser"]) for s in screens.recent()] == [("192.168.1.40", "Fire TV")]
    assert screens.recent(now=screens.recent()[0]["seen"] + 25 * 3600) == []  # forgotten after a day
    assert describe_browser("") == "Unknown screen"


# ------------------------------------------------------------------ Settings → Wall screen
def test_wall_settings_need_the_login(client):
    assert client.get("/api/wall").status_code == 401
    assert client.put("/api/wall", json={"enabled": True}).status_code == 401
    assert client.post("/api/wall/new-address").status_code == 401


def test_dashboard_port_never_serves_the_wall(client, auth):
    from app.main import settings

    client.put("/api/wall", json={"enabled": True}, headers=auth)
    path = f"/wall/{settings.wall_secret()}"
    assert client.get(path).status_code == 401  # no login: refused, like every page here
    assert client.get(path, headers=auth).status_code == 404  # and not here even when signed in
    client.put("/api/wall", json={"enabled": False}, headers=auth)


def test_switching_on_gives_an_address_and_opens_the_port(client, auth):
    from tests.conftest import WALL_PORT

    view = client.get("/api/wall", headers=auth).json()
    assert view["enabled"] is False and view["path"] == ""

    view = client.put("/api/wall", json={"enabled": True}, headers=auth).json()
    assert view["enabled"] and view["running"] and view["port"] == WALL_PORT
    first = view["path"]
    assert first.startswith("/wall/") and first.endswith("/") and len(first) > 36

    # Off and on again keeps the address, so screens don't need setting up again.
    client.put("/api/wall", json={"enabled": False}, headers=auth)
    assert client.put("/api/wall", json={"enabled": True}, headers=auth).json()["path"] == first

    # A new address cuts off the old one.
    second = client.post("/api/wall/new-address", headers=auth).json()["path"]
    assert second != first

    view = client.put("/api/wall", json={"enabled": False}, headers=auth).json()
    assert view["running"] is False and view["path"] == ""
    assert client.put("/api/wall", json={"enabled": "yes"}, headers=auth).status_code == 400


def test_wall_is_off_in_the_backup_without_its_secret(client, auth):
    from app.main import settings

    client.put("/api/wall", json={"enabled": True}, headers=auth)
    backup = client.get("/api/settings/backup", headers=auth).text
    assert "## Wall screen" in backup and "Wall screen: **on**" in backup
    assert settings.wall_secret() not in backup
    client.put("/api/wall", json={"enabled": False}, headers=auth)


def _local_address() -> str:
    """This machine's own address on its network, if it has a private one."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("10.255.255.255", 1))
            return probe.getsockname()[0]
        except OSError:
            return ""


def test_real_wall_port_answers_on_site_and_refuses_loopback(client, auth):
    from tests.conftest import WALL_PORT

    path = client.put("/api/wall", json={"enabled": True}, headers=auth).json()["path"]
    try:
        # From this machine itself (loopback): refused, as it isn't a screen on the network.
        assert httpx.get(f"http://127.0.0.1:{WALL_PORT}{path}state").status_code == 403
        local = _local_address()
        if not from_local_network(local, {}):
            pytest.skip("this machine has no local-network address to test from")
        answer = httpx.get(f"http://{local}:{WALL_PORT}{path}state")
        assert answer.status_code == 200 and "devices" in answer.json()
    finally:
        client.put("/api/wall", json={"enabled": False}, headers=auth)
    with pytest.raises(httpx.ConnectError):  # switched off: the port is closed
        httpx.get(f"http://127.0.0.1:{WALL_PORT}{path}state")
