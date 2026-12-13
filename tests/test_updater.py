"""
Tests for updater/boxbeacon_update.py - the decisions it makes.

Running git and Docker is checked by hand in Test 2 (dev release checklist);
these tests cover the choices: when to ask GitHub, when to update, and when
not to.

What it needs: nothing; no network, git or Docker is used.
"""

import importlib.util
from pathlib import Path

import pytest

# The updater is a stand-alone script, not part of the app package, so load it from its file.
SCRIPT = Path(__file__).resolve().parent.parent / "updater" / "boxbeacon_update.py"
spec = importlib.util.spec_from_file_location("boxbeacon_update", SCRIPT)
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)

HOUR = 60 * 60


def test_github_is_asked_hourly():
    assert updater.time_to_check_github(last_check=0, now=HOUR, check_now=False) is True
    assert updater.time_to_check_github(last_check=HOUR, now=HOUR + 59 * 60, check_now=False) is False


def test_check_now_asks_github_straight_away():
    assert updater.time_to_check_github(last_check=HOUR, now=HOUR + 60, check_now=True) is True


@pytest.mark.parametrize(
    "current, latest, auto, now, failed, expected",
    [
        ("0.1.0", "v0.2.0", True, False, "", True),  # newer, automatic: update
        ("0.1.0", "v0.2.0", False, False, "", False),  # automatic off: wait to be asked
        ("0.1.0", "v0.2.0", False, True, "", True),  # ...unless "Update now" was pressed
        ("0.2.0", "v0.2.0", True, True, "", False),  # already on it
        ("0.3.0", "v0.2.0", True, True, "", False),  # never go backwards
        ("0.1.0", "", True, True, "", False),  # nothing found yet
        ("0.1.0", "v0.2.0", True, False, "v0.2.0", False),  # failed before: don't retry every 5 minutes
        ("0.1.0", "v0.2.0", True, True, "v0.2.0", True),  # ...but "Update now" tries again
    ],
)
def test_when_to_update(current, latest, auto, now, failed, expected):
    assert updater.should_update(current, latest, auto, now, failed) is expected


def test_env_file_is_read(tmp_path):
    env = tmp_path / ".env"
    env.write_text('# a comment\nAGENT_TOKEN="abc123"\n\nBOXBEACON_PORT=8090\nNOT A SETTING\n')
    assert updater.read_env(env) == {"AGENT_TOKEN": "abc123", "BOXBEACON_PORT": "8090"}


def test_missing_env_file_gives_nothing(tmp_path):
    assert updater.read_env(tmp_path / "missing") == {}


def test_update_reports_every_step_in_order(monkeypatch):
    # Pretend git and Docker work, and the new version answers straight away.
    monkeypatch.setattr(updater, "run_command", lambda *command, timeout=300: "")
    monkeypatch.setattr(updater, "edited_files", lambda: [])
    monkeypatch.setattr(updater, "version_inside", lambda tag: tag.lstrip("v"))
    monkeypatch.setattr(updater, "wait_until_running", lambda port, version: True)
    seen = []
    state, message, _ = updater.update_to("v9.9.9", "8080", lambda step, note: seen.append(step))
    assert state == "updated"
    assert seen == [1, 2, 3, 4]


def test_failed_update_says_it_is_going_back(monkeypatch):
    monkeypatch.setattr(updater, "run_command", lambda *command, timeout=300: "")
    monkeypatch.setattr(updater, "edited_files", lambda: [])
    monkeypatch.setattr(updater, "version_inside", lambda tag: tag.lstrip("v"))
    monkeypatch.setattr(updater, "wait_until_running", lambda port, version: False)
    notes = []
    state, message, _ = updater.update_to("v9.9.9", "8080", lambda step, note: notes.append(note))
    assert state == "failed"
    assert "Going back" in notes[-1] or "Going back" in " ".join(notes)


def test_edited_files_stop_the_update_before_any_step(monkeypatch):
    monkeypatch.setattr(updater, "edited_files", lambda: ["docker-compose.yml"])
    seen = []
    state, message, _ = updater.update_to("v9.9.9", "8080", lambda step, note: seen.append(step))
    assert state == "blocked" and "docker-compose.yml" in message and seen == []


def test_release_with_the_wrong_version_inside_is_refused_before_building(monkeypatch):
    # v0.3.0 was once published before its version change was merged: it said 0.2.0 inside.
    commands = []
    monkeypatch.setattr(updater, "run_command", lambda *command, timeout=300: commands.append(command[:2]) or "")
    monkeypatch.setattr(updater, "edited_files", lambda: [])
    monkeypatch.setattr(updater, "version_inside", lambda tag: "0.2.0")
    state, message, _ = updater.update_to("v0.3.0", "8080")
    assert state == "failed" and "0.2.0" in message and "Nothing was changed" in message
    assert ("docker", "compose") not in commands  # no wasted build


def test_final_report_is_retried_until_box_beacon_answers(monkeypatch):
    answers = [ConnectionResetError("restarting"), ConnectionResetError("restarting"), {"ok": True}]

    def call(*args, **kwargs):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(updater, "call_dashboard", call)
    monkeypatch.setattr(updater.time, "sleep", lambda seconds: None)
    assert updater.tell_dashboard("8080", "token", {"state": "failed"}) is True
    assert answers == []  # it kept trying until the third go worked


def test_final_report_gives_up_eventually(monkeypatch):
    def down(*args, **kwargs):
        raise ConnectionResetError("down")

    monkeypatch.setattr(updater, "call_dashboard", down)
    monkeypatch.setattr(updater.time, "sleep", lambda seconds: None)
    assert updater.tell_dashboard("8080", "token", {}, attempts=3) is False
