"""
Tests for app/settings.py and the Settings and updater parts of app/main.py.

The Settings window needs the dashboard login; the updater uses AGENT_TOKEN
instead. These tests check both doors, and that a "Check now" press reaches
the updater and is cleared once the updater has dealt with it.

What it needs: the shared test setup in conftest.py.
"""

import pytest

from app.settings import Settings, version_tuple
from tests.conftest import TOKEN_HEADER


@pytest.fixture(autouse=True)
def fresh_settings(tmp_path, monkeypatch):
    """Give every test its own empty settings file."""
    monkeypatch.setattr("app.main.settings", Settings(tmp_path))


# ------------------------------------------------------------------ versions
@pytest.mark.parametrize(
    "older, newer",
    [("0.1.0", "0.2.0"), ("v0.9.0", "v0.10.0"), ("0.2.0", "1.0.0"), ("0.2", "0.2.1")],
)
def test_versions_compare_as_numbers(older, newer):
    assert version_tuple(older) < version_tuple(newer)


# ------------------------------------------------------------------ the Settings window (login needed)
def test_settings_need_login(client):
    assert client.get("/api/settings").status_code == 401
    assert client.post("/api/updates/check").status_code == 401


def test_automatic_updates_start_on(client, auth):
    assert client.get("/api/settings", headers=auth).json()["auto_update"] is True


def test_turn_automatic_updates_off_and_it_is_kept(client, auth, tmp_path):
    reply = client.put("/api/settings", headers=auth, json={"auto_update": False})
    assert reply.json()["auto_update"] is False
    assert Settings(tmp_path).values["auto_update"] is False  # saved to disk


def test_bad_setting_is_refused(client, auth):
    assert client.put("/api/settings", headers=auth, json={"auto_update": "yes"}).status_code == 400


def test_update_now_needs_a_newer_version(client, auth):
    assert client.post("/api/updates/install", headers=auth).status_code == 409


def test_updater_not_running_until_it_reports(client, auth):
    assert client.get("/api/settings", headers=auth).json()["updater_running"] is False


# ------------------------------------------------------------------ the updater (token needed)
def test_updater_needs_the_agent_token(client, auth):
    assert client.get("/api/updater/instructions").status_code == 401
    assert client.get("/api/updater/instructions", headers=auth).status_code == 401  # the password is not enough


def test_check_now_reaches_the_updater_then_clears(client, auth):
    client.post("/api/updates/check", headers=auth)
    assert client.get("/api/updater/instructions", headers=TOKEN_HEADER).json()["check_now"] is True

    report = {"checked_at": 1_800_000_000, "latest": "v99.0.0", "state": "update_available", "message": "v99.0.0 is available."}
    assert client.post("/api/updater/report", headers=TOKEN_HEADER, json=report).status_code == 200

    assert client.get("/api/updater/instructions", headers=TOKEN_HEADER).json()["check_now"] is False
    shown = client.get("/api/settings", headers=auth).json()
    assert shown["updater_running"] is True
    assert shown["update_available"] is True
    assert shown["updater"]["latest"] == "v99.0.0"


def test_update_now_reaches_the_updater(client, auth):
    client.post("/api/updater/report", headers=TOKEN_HEADER, json={"checked_at": 1_800_000_000, "latest": "v99.0.0"})
    assert client.post("/api/updates/install", headers=auth).status_code == 200
    assert client.get("/api/updater/instructions", headers=TOKEN_HEADER).json()["update_now"] is True


def test_updater_report_is_trimmed(client, auth):
    client.post("/api/updater/report", headers=TOKEN_HEADER, json={"message": "x" * 5000, "unexpected": "dropped"})
    updater = client.get("/api/settings", headers=auth).json()["updater"]
    assert len(updater["message"]) == 500
    assert "unexpected" not in updater


def test_update_progress_is_kept_for_the_progress_bar(client, auth):
    progress = {"state": "updating", "step": 2, "steps": 4, "step_name": "Building",
                "started_at": 1_800_000_000, "step_started_at": 1_800_000_030, "build_estimate": 420, "message": "Building"}
    client.post("/api/updater/report", headers=TOKEN_HEADER, json=progress)
    updater = client.get("/api/settings", headers=auth).json()["updater"]
    assert updater["step"] == 2 and updater["steps"] == 4 and updater["step_name"] == "Building"
    assert updater["build_estimate"] == 420


def test_progress_numbers_must_be_numbers(client, auth):
    client.post("/api/updater/report", headers=TOKEN_HEADER, json={"step": "<script>", "started_at": True})
    updater = client.get("/api/settings", headers=auth).json()["updater"]
    assert "step" not in updater and "started_at" not in updater


# ------------------------------------------------------------------ QNAP storage in Settings
from app.settings import parse_address  # noqa: E402


@pytest.mark.parametrize(
    "typed, host, port, ssl",
    [
        ("192.168.10.20", "192.168.10.20", 443, True),
        ("192.168.10.20:8080", "192.168.10.20", 8080, False),  # QNAP's plain-http port
        ("https://192.168.10.20:8080", "192.168.10.20", 8080, True),  # unless https:// was typed
        ("http://nas.local", "nas.local", 8080, False),
        (" nas.local:5001 ", "nas.local", 5001, True),
    ],
)
def test_addresses_are_understood(typed, host, port, ssl):
    assert parse_address(typed) == {"host": host, "port": port, "ssl": ssl}


@pytest.mark.parametrize("typed", ["", "192.168.10.20:99999", "nas local", "ftp://nas", "1.2.3.4; rm -rf /"])
def test_nonsense_addresses_are_refused(typed):
    with pytest.raises(ValueError):
        parse_address(typed)


QNAPS = {"username": "boxbeacon", "password": "nas-password-1",
         "devices": [{"name": "NAS1", "address": "192.168.10.20"}, {"name": "", "address": "192.168.10.21:8080"}]}


def test_qnap_settings_need_login(client):
    assert client.put("/api/settings/qnap", json=QNAPS).status_code == 401


def test_qnaps_are_saved_and_watched(client, auth):
    from app import main

    shown = client.put("/api/settings/qnap", headers=auth, json=QNAPS).json()["qnap"]
    assert [d["name"] for d in shown["devices"]] == ["NAS1", "QNAP 192.168.10.21"]
    assert shown["password_saved"] is True
    assert [c.name for c in main.settings_qnaps] == ["NAS1", "QNAP 192.168.10.21"]
    assert all(c.source in main.collector_tasks for c in main.settings_qnaps)  # they are running


def test_password_is_never_sent_back(client, auth):
    client.put("/api/settings/qnap", headers=auth, json=QNAPS)
    page = client.get("/api/settings", headers=auth).text
    assert "nas-password-1" not in page


def test_empty_password_keeps_the_saved_one(client, auth):
    from app import main

    client.put("/api/settings/qnap", headers=auth, json=QNAPS)
    client.put("/api/settings/qnap", headers=auth, json={**QNAPS, "password": ""})
    assert main.settings.qnap_entries()[0]["password"] == "nas-password-1"


def test_removing_all_addresses_stops_watching(client, auth):
    from app import main

    client.put("/api/settings/qnap", headers=auth, json=QNAPS)
    client.put("/api/settings/qnap", headers=auth, json={**QNAPS, "devices": []})
    assert main.settings_qnaps == []


@pytest.mark.parametrize(
    "change, problem",
    [
        ({"username": ""}, "username"),
        ({"devices": [{"address": "not an address!"}]}, "not an address"),
        ({"devices": [{"address": "192.168.10.20"}, {"address": "192.168.10.20"}]}, "twice"),
    ],
)
def test_mistakes_are_explained_and_nothing_is_saved(client, auth, change, problem):
    reply = client.put("/api/settings/qnap", headers=auth, json={**QNAPS, **change})
    assert reply.status_code == 400
    assert problem in reply.json()["detail"]
    assert client.get("/api/settings", headers=auth).json()["qnap"]["devices"] == []


def test_first_save_needs_a_password(client, auth):
    reply = client.put("/api/settings/qnap", headers=auth, json={**QNAPS, "password": ""})
    assert reply.status_code == 400 and "password" in reply.json()["detail"]


def test_settings_file_is_private(tmp_path):
    import stat

    settings = Settings(tmp_path)
    settings.set_qnaps("boxbeacon", "secret", [{"address": "192.168.10.20"}])
    assert stat.S_IMODE((tmp_path / "settings.json").stat().st_mode) == 0o600
