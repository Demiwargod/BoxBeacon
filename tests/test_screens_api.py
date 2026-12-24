"""
Tests for the routes behind the new screens, driven the way the page drives them.

What it needs: the test browser and login from conftest.py.
"""

import hashlib
import itertools
import time

import pytest

from tests.conftest import TOKEN_HEADER


def report(client, ident="desk-pi", cpu=10, disk=20, **more):
    """A Pi reports."""
    return client.post("/api/agent/report", headers=TOKEN_HEADER, json={
        "id": ident, "name": "Desk Pi", "type": "pi", "ip": "192.168.77.5", "metrics": {"cpu_percent": cpu, "mem_percent": 30},
        "disks": [{"mount": "/", "percent": disk}], **more})


NUMBERS = itertools.count(1)


@pytest.fixture
def pi(client, auth):
    """A Pi with a nearly full disk, and its issue. A different one for each test, forgotten again afterwards."""
    from app import main
    ident = f"desk-pi-{next(NUMBERS)}"
    report(client, ident, disk=97)
    start = time.time() - 200  # so the issue opened a moment ago, before anything the tests do to it
    for later in range(0, 200, 30):
        main.look_for_issues(start + later)
    yield f"agent:{ident}"
    if f"agent:{ident}" in main.store.devices:
        client.delete(f"/api/devices/agent:{ident}", headers=auth)


def issue_of(client, auth, device):
    return next(i for i in client.get("/api/issues", headers=auth).json()["issues"] if i["device_id"] == device)


# ------------------------------------------------------------------ issues, mutes and maintenance
def test_a_full_disk_becomes_an_issue_you_can_work_on(client, auth, pi):
    issue = issue_of(client, auth, pi)
    assert issue["level"] == "crit" and "97%" in issue["detail"]
    device = next(d for d in client.get("/api/state", headers=auth).json()["devices"] if d["id"] == pi)
    assert device["issues"] == {"Disk /": issue["id"]}
    where = f"/api/issues/{issue['id']}"
    client.post(f"{where}/comment", headers=auth, json={"text": "Looking now"})
    client.post(f"{where}/owner", headers=auth, json={"owner": "admin"})
    whole = client.get(where, headers=auth).json()
    assert whole["owner"] == "admin" and [s["text"] for s in whole["story"]][-2:] == ["Looking now", "admin took this issue"]
    assert client.post(f"{where}/owner", headers=auth, json={"owner": "Nobody Real"}).status_code == 400
    assert client.post(f"{where}/resolve", headers=auth, json={}).json()["status"] == "resolved"
    assert client.post(f"{where}/resolve", headers=auth, json={}).status_code == 400
    assert client.get("/api/issues/999999", headers=auth).status_code == 404


def test_mute_and_unmute(client, auth, pi):
    issue = issue_of(client, auth, pi)
    muted = client.post("/api/mutes", headers=auth, json={"kind": "issue", "id": str(issue["id"]), "hours": 2, "note": "Later"})
    assert muted.status_code == 200
    assert issue_of(client, auth, pi)["quiet"]["note"] == "Later"
    assert client.post("/api/mutes", headers=auth, json={"kind": "issue", "id": str(issue["id"]), "hours": 9}).status_code == 400
    for wrong in ({"kind": "device", "id": "nope", "hours": 1}, {"kind": "area", "id": "nope", "hours": 1}, {"kind": "issue", "id": "x", "hours": 1}, {}):
        assert client.post("/api/mutes", headers=auth, json=wrong).status_code == 400
    assert client.delete(f"/api/mutes/{muted.json()['mutes'][0]['id']}", headers=auth).json()["mutes"] == []
    assert client.delete("/api/mutes/999999", headers=auth).status_code == 404


def test_plan_change_and_remove_maintenance(client, auth, pi):
    window = {"name": "Updates", "repeat": "weekly", "days": [1], "start": "04:00", "end": "07:00", "targets": [{"kind": "device", "id": pi}]}
    made = client.put("/api/maintenance", headers=auth, json=window).json()["windows"][0]
    assert made["when"] == "Every Tuesday, 04:00 to 07:00" and made["covers"] == ["Desk Pi"] and made["next"] > time.time()
    changed = client.put("/api/maintenance", headers=auth, json={**window, "id": made["id"], "name": "Patches"}).json()["windows"]
    assert [w["name"] for w in changed] == ["Patches"]
    assert client.put("/api/maintenance", headers=auth, json={**window, "days": []}).status_code == 400
    assert client.delete(f"/api/maintenance/{made['id']}", headers=auth).json()["windows"] == []
    assert client.delete(f"/api/maintenance/{made['id']}", headers=auth).status_code == 400


# ------------------------------------------------------------------ graphs
def test_a_reported_reading_can_be_graphed(client, auth, pi):
    got = client.get(f"/api/history/{pi}?label=CPU&span=day", headers=auth).json()
    assert {label["label"] for label in got["labels"]} == {"CPU", "Memory", "Disk /"} and got["points"][-1][1] == 10
    assert client.get(f"/api/history/{pi}?label=CPU&span=decade", headers=auth).status_code == 400
    client.delete(f"/api/devices/{pi}", headers=auth)
    assert client.get(f"/api/history/{pi}", headers=auth).json()["labels"] == []


def test_history_limits(client, auth):
    good = {"days": 14, "max_gb": 5, "daily": True, "daily_days": 365, "event_days": 365}
    assert client.put("/api/settings/history", headers=auth, json=good).json()["days"] == 14
    for wrong in ({"days": 0}, {"days": 91}, {"max_gb": 0}, {"daily_days": 5}, {"event_days": "x"}):
        assert client.put("/api/settings/history", headers=auth, json={**good, **wrong}).status_code == 400
    assert client.get("/api/settings/history", headers=auth).json()["usage"]["bytes"] > 0
    client.put("/api/settings/history", headers=auth, json={**good, "days": 30, "max_gb": 30})


# ------------------------------------------------------------------ email settings
def test_email_settings_keep_secrets_to_themselves(client, auth, monkeypatch):
    ids = {"tenant": "9d1c0000-0000-4000-8000-000000000001", "client_id": "9d1c0000-0000-4000-8000-000000000002"}
    good = {"enabled": True, "how": "m365", "from": "alerts@example.com", **ids, "secret": "top-secret", "link": "https://192.168.1.50:8444",
            "recipients": [{"email": "Ops@Example.com", "gets": "all"}]}
    saved = client.put("/api/settings/email", headers=auth, json=good)
    assert saved.status_code == 200 and "top-secret" not in saved.text and saved.json()["secret_saved"]
    assert client.put("/api/settings/email", headers=auth, json={**good, "secret": ""}).status_code == 200  # an empty box keeps it
    for wrong in ({"from": "x"}, {"tenant": "x"}, {"recipients": []}, {"recipients": [{"email": "x", "gets": "all"}]}, {"how": "pigeon"},
                  {"recipients": [{"email": "a@x.co", "gets": "some"}]}, {"link": "nonsense"}, {"how": "smtp", "host": ""},
                  {"how": "smtp", "host": "mail.example.com", "port": 0}, {"how": "smtp", "host": "mail.example.com", "username": "u"}):
        assert client.put("/api/settings/email", headers=auth, json={**good, **wrong}).status_code == 400, wrong
    assert "top-secret" not in client.get("/api/settings/backup", headers=auth).text
    sent = []

    async def fake(conf, to, subject, text, html):
        sent.append((conf["secret"], to))

    monkeypatch.setattr("app.api_watch.send", fake)
    assert client.post("/api/settings/email/test", headers=auth, json={"to": "ops@example.com"}).json() == {"sent": "ops@example.com"}
    assert sent == [("top-secret", "ops@example.com")]
    assert client.post("/api/settings/email/test", headers=auth, json={"to": "stranger@example.com"}).status_code == 400
    from app.main import settings
    settings.forget("email")


def test_an_alert_reaches_the_outbox(client, auth):
    from app import main
    main.settings.values["email"].update({"enabled": True, "from": "a@x.co", "recipients": [{"email": "ops@x.co", "gets": "all"}]})
    report(client, "alarm-pi", disk=97)
    start = time.time()
    for later in range(0, 200, 30):
        main.look_for_issues(start + later)
    subjects = [row[0] for row in main.store.db.execute("SELECT subject FROM outbox")]
    assert any(subject.startswith("Critical: Desk Pi") for subject in subjects)
    main.settings.forget("email")
    main.store.db.execute("DELETE FROM outbox")
    client.delete("/api/devices/agent:alarm-pi", headers=auth)


# ------------------------------------------------------------------ certificates and New devices
def test_add_and_remove_a_website(client, auth, monkeypatch):
    from app import main
    monkeypatch.setattr(main.site_certificates, "reader", lambda host, port: {
        "checked": time.time(), "expires": time.time() + 10 * 86400, "issuer": "Let's Encrypt", "trusted": True, "renewal": "", "problem": ""})
    row = client.post("/api/certificates", headers=auth, json={"name": "Shop", "address": "https://shop.invalid"}).json()["rows"][0]
    assert row["level"] == "warn" and "runs out in" in row["words"]
    assert client.get("/api/state", headers=auth).json()["menu"]["certificates"] == 1
    assert client.put("/api/certificates", headers=auth, json={"amber": 5, "red": 2}).json()["rows"][0]["level"] == "ok"
    assert client.put("/api/certificates", headers=auth, json={"amber": 2, "red": 5}).status_code == 400
    assert client.post("/api/certificates", headers=auth, json={"address": "shop.invalid"}).status_code == 400
    client.put("/api/certificates", headers=auth, json={"amber": 14, "red": 3})
    assert client.delete(f"/api/certificates/{row['id']}", headers=auth).json()["rows"] == []


def test_watch_something_found_then_stop(client, auth):
    from app import main
    got = client.post("/api/checks", headers=auth, json={"name": "Upstairs printer", "how": "port", "host": "127.0.0.1", "port": 9, "type": "printer"})
    assert got.status_code == 200, got.text
    check = main.settings.values["watch"]["checks"][0]
    ident = f"watched:added:{check['id']}"
    assert main.settings.values["device_types"]["assign"][ident] == "printer"
    for wrong in ({"host": "-c 1 x"}, {"host": ""}, {"name": ""}, {"how": "magic"}, {"port": "x"}, {"name": "Upstairs printer"}):
        body = {"name": "Other", "how": "port", "host": "127.0.0.1", "port": 9, **wrong}
        assert client.post("/api/checks", headers=auth, json=body).status_code == 400, wrong
    assert client.delete(f"/api/devices/{ident}", headers=auth).status_code == 200
    assert main.settings.values["watch"]["checks"] == [] and ident not in main.settings.values["device_types"]["assign"]


def test_whats_watched_isnt_listed_as_new(client, auth, pi):
    from app import main
    now = time.time()
    for address in ("192.168.77.5", "192.168.77.6"):
        main.store.db.execute("INSERT OR REPLACE INTO found VALUES (?,'','','','unknown',?,?,0)", (address, now, now))
    assert [i["address"] for i in client.get("/api/scan", headers=auth).json()["new"]] == ["192.168.77.6"]
    client.post("/api/scan/ignore", headers=auth, json={"address": "192.168.77.6", "ignored": True})
    assert client.get("/api/scan", headers=auth).json()["new"] == []
    main.store.db.execute("DELETE FROM found")


def test_the_scan_needs_a_network_first(client, auth):
    assert client.post("/api/scan/start", headers=auth).status_code == 400
    assert client.put("/api/scan", headers=auth, json={"networks": "8.8.8.0/24"}).status_code == 400


def test_a_pi_is_added_with_a_line_that_works_once(client, auth):
    from app.main import secure
    before, secure.state["address"] = secure.state["address"], "192.168.1.50:8090"
    line = client.post("/api/checks/linux", headers=auth, json={"name": "Door sign Pi"}).json()["line"]
    code = line.split("X-Enrol-Code: ")[1].split("'")[0]
    assert "http://192.168.1.50:8090/api/enrol/linux | sudo python3 -c " in line
    first = client.get("/api/enrol/linux", headers={"X-Enrol-Code": code})
    assert hashlib.sha256(first.content).hexdigest() in line  # what arrives is what the line expects
    assert first.status_code == 200 and "'Door sign Pi'" in first.text and "test-agent-token" in first.text
    compile(first.text, "installer", "exec")
    assert client.get("/api/enrol/linux", headers={"X-Enrol-Code": code}).status_code == 403
    assert client.post("/api/checks/linux", headers=auth, json={"name": "x$(reboot)"}).status_code == 400
    secure.state["address"] = before


def test_connected_through(client, auth, pi):
    from app import main
    report(client, "switch-pi")
    assert client.put(f"/api/joins/{pi}", headers=auth, json={"to": "agent:switch-pi"}).status_code == 200
    assert main.network.connected_through(pi) == "agent:switch-pi" and main.network.found_link(pi) == ""  # a person said so
    for wrong in (pi, "nobody"):
        assert client.put(f"/api/joins/{pi}", headers=auth, json={"to": wrong}).status_code == 400
    assert client.put("/api/joins/nobody", headers=auth, json={"to": pi}).status_code == 404
    client.put(f"/api/joins/{pi}", headers=auth, json={"to": ""})
    assert main.network.connected_through(pi) == ""
    client.delete("/api/devices/agent:switch-pi", headers=auth)


def test_the_wall_screen_shows_none_of_the_new_details(client, auth, pi):
    from app import main
    from app.wall import wall_view
    shown = str(wall_view(main.state_payload()))
    for private in ("address", "issues", "quiet", "behind", "192.168.77.5", "menu"):
        assert private not in shown
