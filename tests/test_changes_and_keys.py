"""
Tests for who changed what (app/change_log.py), and keys for other programs (app/keys.py, app/api_outside.py).

Run with: pytest tests/test_changes_and_keys.py
"""

import csv
import io
import sqlite3

import pytest

from app.change_log import QUIET, WORDS, ChangeLog
from tests.test_users import every_route

NOW = 1_800_000_000.0


# ------------------------------------------------------------------ who changed what
def test_every_address_that_changes_something_is_covered():
    """A new page that changes something can't be left out of the log by accident."""
    changing = {(method, path) for method, path in every_route() if method not in ("GET", "HEAD", "OPTIONS")}
    assert changing - set(WORDS) - QUIET == set(), "add these to WORDS or QUIET in app/change_log.py"


def lines(client, auth, search=""):
    """The log, as "who: what (about)"."""
    return [f"{c['who']}: {c['what']} ({c['about']})" for c in client.get(f"/api/settings/changes?search={search}", headers=auth).json()["changes"]]


def test_changes_say_who_and_to_what(client, auth):
    client.post("/api/checks", headers=auth, json={"name": "Lobby lamp", "how": "ping", "host": "192.168.9.9", "type": "light"})
    made = client.post("/api/settings/alerts/channels", headers=auth, json={"kind": "phone", "name": "Sam's phone", "gets": "all", "token": "tk_very_secret_token"}).json()["added"]
    client.request("DELETE", f"/api/settings/alerts/channels/{made}", headers=auth)
    said = lines(client, auth)
    assert said[0] == "admin: Stopped sending alerts somewhere (Sam's phone)" and said[1] == "admin: Added somewhere to send alerts (Sam's phone)" and said[2] == "admin: Started watching something (Lobby lamp)"
    assert "very_secret" not in client.get("/api/settings/changes", headers=auth).text and lines(client, auth, "lobby") == ["admin: Started watching something (Lobby lamp)"]
    # What's refused, or changes nothing, isn't in it.
    before = len(lines(client, auth))
    client.post("/api/checks", headers=auth, json={"name": "", "how": "ping", "host": ""})
    client.post("/api/updates/check", headers=auth)
    assert len(lines(client, auth)) == before
    from app import main
    lamp = next(check["id"] for check in main.settings.values["watch"]["checks"] if check["name"] == "Lobby lamp")
    client.request("DELETE", f"/api/devices/watched:added:{lamp}", headers=auth)


def test_wrong_passwords_are_noted_but_not_again_and_again():
    log = ChangeLog(sqlite3.connect(":memory:"))
    for second in range(50):
        log.wrong_password("Admin", "192.168.1.66", NOW + second)
    log.wrong_password("admin", "192.168.1.67", NOW + 60)
    log.wrong_password("admin", "192.168.1.66", NOW + 700)
    assert [(c["who"], c["about"]) for c in log.listing()] == [("Someone at 192.168.1.66", "admin"), ("Someone at 192.168.1.67", "admin"), ("Someone at 192.168.1.66", "Admin")]


def test_a_name_typed_at_the_sign_in_page_cant_do_anything_in_a_spreadsheet(client, auth):
    """A stranger chooses that name, and an admin opens it in Excel."""
    from app import main
    main.changes.wrong_password('=HYPERLINK("http://evil.example")', "192.168.1.66")
    sheet = client.get("/api/settings/changes/sheet", headers=auth).content.decode("utf-8-sig")
    assert "HYPERLINK" in sheet and not any(cell.startswith(("=", "+", "-", "@")) for row in csv.reader(io.StringIO(sheet)) for cell in row)


def test_searching_and_turning_the_page():
    log = ChangeLog(sqlite3.connect(":memory:"))
    for number in range(30):
        log.note("Sam", "Muted alerts", f"NAS_{number}", now=NOW + number)
    assert len(log.listing(limit=10)) == 10 and log.listing(before=5)[0]["id"] == 4 and [c["about"] for c in log.listing("nas_7")] == ["NAS_7"] and log.listing("100%") == []
    log.prune(30, NOW + 60 * 86400)
    assert log.listing() == []


def test_the_log_is_for_admins_and_downloads(client, auth):
    from app.users import may
    assert not may("power", "GET", "/api/settings/changes") and not may("reader", "GET", "/api/settings/changes/sheet")
    rows = list(csv.reader(io.StringIO(client.get("/api/settings/changes/sheet", headers=auth).content.decode("utf-8-sig"))))
    assert rows[0] == ["When", "Who", "What", "What it was about", "Signed in with"] and len(rows) > 1


# ------------------------------------------------------------------ keys
@pytest.fixture
def key(client, auth):
    """A key for one program, taken away again afterwards."""
    made = client.post("/api/settings/keys", headers=auth, json={"name": "Grafana"}).json()
    yield made["key"]
    from app import main
    main.keys.all.clear()


def test_a_key_can_look_and_do_nothing_else(client, auth, key):
    bearer = {"Authorization": f"Bearer {key}"}
    for path in ("summary", "devices", "issues", "issues?status=all", "switches", "internet?days=7"):
        assert client.get(f"/api/v1/{path}", headers=bearer).status_code == 200, path
    assert client.get("/api/v1/summary", headers={"X-Api-Key": key}).status_code == 200
    # Nowhere else, whatever the address is made to look like, and nothing but looking.
    for path in ("/api/state", "/api/settings", "/", "/static/app.js", "/api/v1/../settings", "/api/v1", "/api/export/devices"):
        assert client.get(path, headers=bearer).status_code in (401, 303, 404), path
    for method in ("POST", "PUT", "DELETE"):
        assert client.request(method, "/api/v1/devices", headers=bearer).status_code == 401
    for wrong in ("", "Bearer ", "Bearer bb_", f"Bearer {key}x", f"Bearer {key[:-1]}", "Bearer nonsense"):
        assert client.get("/api/v1/summary", headers={"Authorization": wrong}).status_code == 401, wrong
    ident = client.get("/api/settings/keys", headers=auth).json()["keys"][0]["id"]
    client.request("DELETE", f"/api/settings/keys/{ident}", headers=auth)
    assert client.get("/api/v1/summary", headers=bearer).status_code == 401, "it stops at once"


def test_a_key_is_shown_once_and_only_its_fingerprint_is_kept(client, auth, key):
    from app import main
    listed = client.get("/api/settings/keys", headers=auth)
    assert key not in listed.text and listed.json()["keys"][0]["end"] == key[-4:] and key not in main.settings.path.read_text()
    assert client.post("/api/settings/keys", headers=auth, json={"name": "grafana"}).status_code == 400 and client.post("/api/settings/keys", headers=auth, json={"name": ""}).status_code == 400
    assert client.request("DELETE", "/api/settings/keys/k-nothing", headers=auth).status_code == 404


def test_what_a_program_is_told(client, key, office):
    """These names are a promise. If this test has to change, other people's programs break."""
    bearer = {"Authorization": f"Bearer {key}"}
    summary = client.get("/api/v1/summary", headers=bearer).json()
    assert set(summary) == {"version", "time", "devices", "status", "open_issues", "internet_up"} and set(summary["status"]) == {"ok", "warning", "critical", "down", "offline", "unknown", "not_watched"}
    device = next(d for d in client.get("/api/v1/devices", headers=bearer).json()["devices"] if d["id"] == "switch:bccf4f000001")
    assert set(device) == {"id", "name", "type", "area", "make", "model", "address", "mac", "status", "problem", "since", "last_seen", "connected_to", "port", "where", "readings", "checks"}
    assert client.get("/api/v1/devices/switch:bccf4f000001", headers=bearer).json()["name"] == "Office switch" and client.get("/api/v1/devices/nothing", headers=bearer).status_code == 404
    switch = next(s for s in client.get("/api/v1/switches", headers=bearer).json()["switches"] if s["name"] == "Office switch")
    assert set(switch["ports"][0]) == {"number", "in_use", "speed_mbps", "device", "device_id", "address", "mac", "guessed", "vlan", "errors_24h"} and switch["ports"][0]["in_use"]
    assert set(client.get("/api/v1/internet", headers=bearer).json()) == {"up", "since", "response_ms", "dropouts", "speed_tests"}
    assert client.get("/api/v1/issues?status=some", headers=bearer).status_code == 400 and client.get("/api/v1/internet?days=0", headers=bearer).status_code == 400
