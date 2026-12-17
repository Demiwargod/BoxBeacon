"""
Tests for app/settings.py and the Settings and updater parts of app/main.py.

The Settings window needs the dashboard login; the updater uses AGENT_TOKEN
instead. These tests check both doors, and that a "Check now" press reaches
the updater and is cleared once the updater has dealt with it.

What it needs: the shared test setup in conftest.py.
"""

import json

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
    assert [c.name for c in main.running if c.kind == "qnap"] == ["NAS1", "QNAP 192.168.10.21"]
    assert all(c.source in main.collector_tasks for c in main.running if c.kind == "qnap")  # they are running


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
    assert [c for c in main.running if c.kind == "qnap"] == []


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


# ------------------------------------------------------------------ UniFi and Home Assistant in Settings
UNIFI = {"url": "https://192.168.10.5:11443", "api_key": "unifi-key-123", "site": "default"}
HA = {"url": "http://192.168.10.101:8123", "token": "eyJhbGciOiJIUzI1NiJ9.abcdefghijklmnop.qrstuvwxyz0123456789"}


def kinds_running(main):
    return sorted(c.kind for c in main.running)


def test_connections_need_login(client):
    assert client.put("/api/settings/connection/unifi", json=UNIFI).status_code == 401


def test_unifi_is_saved_watched_and_its_key_kept_secret(client, auth):
    from app import main

    shown = client.put("/api/settings/connection/unifi", headers=auth, json=UNIFI).json()["unifi"]
    assert shown["configured"] and shown["api_key_saved"] and shown["url"] == UNIFI["url"]
    assert "unifi-key-123" not in client.get("/api/settings", headers=auth).text
    assert "unifi" in kinds_running(main)


def test_home_assistant_is_saved_and_watched(client, auth):
    from app import main

    shown = client.put("/api/settings/connection/homeassistant", headers=auth, json=HA).json()["homeassistant"]
    assert shown["configured"] and shown["token_saved"]
    assert HA["token"] not in client.get("/api/settings", headers=auth).text
    assert "homeassistant" in kinds_running(main)


def test_empty_key_keeps_the_saved_one(client, auth):
    from app import main

    client.put("/api/settings/connection/unifi", headers=auth, json=UNIFI)
    client.put("/api/settings/connection/unifi", headers=auth, json={**UNIFI, "api_key": "", "site": "office"})
    entry = dict(main.settings.connection_entries())["unifi"]
    assert entry["api_key"] == "unifi-key-123" and entry["site"] == "office"


def test_switching_unifi_to_username_and_password_drops_the_key(client, auth):
    from app import main

    client.put("/api/settings/connection/unifi", headers=auth, json=UNIFI)
    client.put("/api/settings/connection/unifi", headers=auth,
               json={"url": UNIFI["url"], "username": "boxbeacon", "password": "local-pass-1"})
    entry = dict(main.settings.connection_entries())["unifi"]
    assert entry["api_key"] == "" and entry["username"] == "boxbeacon"


def test_removing_a_connection_stops_watching_it(client, auth):
    from app import main

    client.put("/api/settings/connection/homeassistant", headers=auth, json=HA)
    shown = client.delete("/api/settings/connection/homeassistant", headers=auth).json()["homeassistant"]
    assert shown["configured"] is False
    assert "homeassistant" not in kinds_running(main)


@pytest.mark.parametrize(
    "kind, body, problem",
    [
        ("unifi", {**UNIFI, "url": "192.168.10.5"}, "not a web address"),
        ("unifi", {**UNIFI, "url": "ftp://192.168.10.5"}, "not a web address"),
        ("unifi", {"url": UNIFI["url"]}, "API key"),
        ("unifi", {"url": UNIFI["url"], "username": "boxbeacon"}, "password"),
        ("unifi", {**UNIFI, "site": "my site!"}, "site"),
        ("homeassistant", {**HA, "url": "http://192.168.10.101:99999"}, "not a web address"),
        ("homeassistant", {"url": HA["url"]}, "token"),
        ("homeassistant", {**HA, "token": "short"}, "token"),
    ],
)
def test_connection_mistakes_are_explained(client, auth, kind, body, problem):
    reply = client.put(f"/api/settings/connection/{kind}", headers=auth, json=body)
    assert reply.status_code == 400 and problem in reply.json()["detail"]


def test_unknown_connection_kind(client, auth):
    assert client.put("/api/settings/connection/printer", headers=auth, json={}).status_code == 404


def test_config_connection_can_be_copied_into_settings(client, auth, monkeypatch):
    from app import main

    monkeypatch.setitem(main.cfg, "homeassistant", [{"name": "Home Assistant", **HA}])
    view = client.get("/api/settings", headers=auth).json()["homeassistant"]
    assert view["from_config"] == [{"name": "Home Assistant", "url": HA["url"], "sign_in": "token"}]
    shown = client.post("/api/settings/connection/homeassistant/adopt", headers=auth).json()["homeassistant"]
    assert shown["configured"] and shown["token_saved"]
    assert dict(main.settings.connection_entries())["homeassistant"]["token"] == HA["token"]


def test_settings_connection_replaces_the_config_one(client, auth, monkeypatch):
    # The same UniFi must never be watched twice.
    from app import main
    from app.collectors.unifi import UniFiCollector

    from_config = UniFiCollector({"name": "UniFi", "url": "https://old:8443", "api_key": "k"}, main.cfg)
    monkeypatch.setattr(main, "collectors", [from_config])
    client.put("/api/settings/connection/unifi", headers=auth, json=UNIFI)
    unifis = [c for c in main.running if c.kind == "unifi"]
    assert len(unifis) == 1 and unifis[0] is not from_config and unifis[0].url == UNIFI["url"]


# ------------------------------------------------------------------ Clear and Backup
def test_clear_qnaps_forgets_everything(client, auth):
    from app import main

    client.put("/api/settings/qnap", headers=auth, json=QNAPS)
    shown = client.delete("/api/settings/qnap", headers=auth).json()["qnap"]
    assert shown == {**shown, "username": "", "password_saved": False, "devices": []}
    assert main.settings.values["qnap"]["password"] == ""
    assert [c for c in main.running if c.kind == "qnap"] == []


def test_backup_needs_login(client):
    assert client.get("/api/settings/backup").status_code == 401


def test_backup_has_settings_but_never_secrets(client, auth):
    client.put("/api/settings/qnap", headers=auth, json=QNAPS)
    client.put("/api/settings/connection/unifi", headers=auth, json=UNIFI)
    client.put("/api/settings/connection/homeassistant", headers=auth, json=HA)
    reply = client.get("/api/settings/backup", headers=auth)
    assert reply.status_code == 200
    assert reply.headers["content-type"].startswith("text/markdown")
    assert 'filename="Box Beacon settings ' in reply.headers["content-disposition"]
    text = reply.text
    for expected in ("192.168.10.20", "192.168.10.21", "8080", "boxbeacon", "NAS1", UNIFI["url"], HA["url"], "API key"):
        assert expected in text
    for secret in ("nas-password-1", "unifi-key-123", HA["token"]):
        assert secret not in text


def test_backup_names_cannot_break_the_table(client, auth):
    client.put("/api/settings/qnap", headers=auth,
               json={**QNAPS, "devices": [{"name": "Left | Right", "address": "192.168.10.20"}]})
    assert "Left \\| Right" in client.get("/api/settings/backup", headers=auth).text


# ------------------------------------------------------------------ Home Assistant: what counts as a problem
def test_home_assistant_starts_with_sensible_limits(client, auth):
    shown = client.get("/api/settings", headers=auth).json()["homeassistant"]
    assert shown["unavailable"] == [5, 20] and shown["errors"] == [1, 10]
    assert shown["warn_on_updates"] is True and shown["ignore"] == ["sensor.*_firmware"]


def test_home_assistant_limits_and_ignore_list_are_saved_and_used(client, auth):
    from app import main

    body = {**HA, "unavailable": ["50", "500"], "errors": [3, 30], "warn_on_updates": False,
            "ignore": "sensor.*_battery\nMEDIA_PLAYER.*\n\nsensor.*_battery\n"}
    shown = client.put("/api/settings/connection/homeassistant", headers=auth, json=body).json()["homeassistant"]
    assert shown["unavailable"] == [50, 500] and shown["errors"] == [3, 30]
    assert shown["warn_on_updates"] is False
    assert shown["ignore"] == ["sensor.*_battery", "media_player.*"]  # tidied: lower case, no blanks, no repeats
    collector = next(c for c in main.running if c.kind == "homeassistant")
    assert collector.unavailable_limits == [50, 500] and collector.ignore == ["sensor.*_battery", "media_player.*"]


def test_saving_only_the_address_keeps_the_limits(client, auth):
    client.put("/api/settings/connection/homeassistant", headers=auth, json={**HA, "unavailable": [50, 500]})
    shown = client.put("/api/settings/connection/homeassistant", headers=auth, json={"url": HA["url"]}).json()
    assert shown["homeassistant"]["unavailable"] == [50, 500]


@pytest.mark.parametrize(
    "change, problem",
    [
        ({"unavailable": [20, 5]}, "must be the same as or more than"),
        ({"unavailable": ["five", 20]}, "whole numbers"),
        ({"errors": [0, 10]}, "from 1 to 100000"),
        ({"ignore": "sensor.office; rm -rf"}, "not an entity pattern"),
    ],
)
def test_home_assistant_limit_mistakes_are_explained(client, auth, change, problem):
    reply = client.put("/api/settings/connection/homeassistant", headers=auth, json={**HA, **change})
    assert reply.status_code == 400 and problem in reply.json()["detail"]


def test_old_settings_files_get_the_new_defaults(tmp_path):
    (tmp_path / "settings.json").write_text('{"homeassistant": {"url": "http://ha.local", "token": "x"}}')
    loaded = Settings(tmp_path).values["homeassistant"]
    assert loaded["url"] == "http://ha.local" and loaded["unavailable"] == [5, 20]


def test_backup_lists_home_assistant_limits(client, auth):
    client.put("/api/settings/connection/homeassistant", headers=auth,
               json={**HA, "unavailable": [50, 500], "ignore": "media_player.*"})
    text = client.get("/api/settings/backup", headers=auth).text
    assert "amber at 50, red at 500" in text and "media_player.*" in text and HA["token"] not in text


def test_qnap_name_clash_with_config_is_shown(client, auth, monkeypatch):
    from app import main
    from app.collectors.qnap import QNAPCollector

    from_config = QNAPCollector({"name": "NAS1", "host": "10.0.0.1", "username": "u", "password": "p"}, main.cfg)
    monkeypatch.setattr(main, "collectors", [from_config])
    shown = client.put("/api/settings/qnap", headers=auth, json=QNAPS).json()["qnap"]
    assert shown["clashes"] == ["NAS1"]


def test_older_smart_home_type_becomes_automation(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"device_types": {
        "assign": {"ha:hub": "smarthome", "pc:1": "computer"},
        "rules": [{"field": "name_contains", "value": "hue", "type": "smarthome"}]}}))
    types = Settings(tmp_path).values["device_types"]
    assert types["assign"] == {"ha:hub": "automation", "pc:1": "computer"}
    assert types["rules"][0]["type"] == "automation"
