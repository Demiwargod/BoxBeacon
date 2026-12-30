"""
Tests for the update helper that runs on a Raspberry Pi or a Linux machine
(agents/updates/boxbeacon_updates.py).

Nothing is installed or restarted here: apt, dpkg and systemd are pretend ones.
What matters is what it believes, what it refuses, and what it says afterwards.

What uses it: pytest.
"""

import hashlib
import importlib.util
import json
import subprocess
import time
from pathlib import Path

import pytest

from tests.conftest import not_on_windows

PROGRAM = Path(__file__).resolve().parent.parent / "agents" / "updates" / "boxbeacon_updates.py"
LISTING = """Listing...
openssl/stable-security 3.5.4-1 arm64 [upgradable from: 3.5.1-1]
nano/stable 8.4-1 arm64 [upgradable from: 8.3-1]
curl/stable,stable-security 8.14.1-3 arm64 [upgradable from: 8.14.1-2]
linux-image-rpi-v8/stable 1:6.12.62-1+rpt1 arm64 [upgradable from: 1:6.12.47-1+rpt1]
; reboot/stable 1 all [upgradable from: 0]
-o/stable 1 all [upgradable from: 0]
kept-back/stable 2 all [upgradable from: 1]
"""
pytestmark = not_on_windows


@pytest.fixture
def helper(tmp_path, monkeypatch):
    """The program, with a folder of its own and a pretend machine underneath."""
    spec = importlib.util.spec_from_file_location("boxbeacon_updates", PROGRAM)
    made = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(made)
    monkeypatch.setattr(made, "FOLDER", tmp_path)
    monkeypatch.setattr(made, "NOT_BY_ITSELF", tmp_path / "apt.conf")
    monkeypatch.setattr(made, "with_systemd", lambda: True)
    monkeypatch.setattr(made, "boot_id", lambda: "boot-1")
    monkeypatch.setattr(made, "kernels", lambda: ("6.12.62", "6.12.62"))
    monkeypatch.setattr(made, "restart_wanted", lambda: False)
    monkeypatch.setattr(made, "applying", lambda: False)
    monkeypatch.setattr(made, "refresh", lambda: True)
    monkeypatch.setattr(made, "at_least", lambda has, wanted: has == wanted)
    made.commands = []
    monkeypatch.setattr(made, "run", lambda *command, **more: made.commands.append(command) or "")
    monkeypatch.setattr(made.subprocess, "run", lambda command, **more: made.commands.append(tuple(command)) or subprocess.CompletedProcess(command, 0, b"", b""))
    return made


def well(**changes):
    """How a machine is when all's well."""
    return {"services": ["cron.service", "ssh.service"], "failed": [], "containers": ["till"], "doors": [22, 80], "free": 9e9, "kernel": "6.12.62", "boot": "boot-0", **changes}


# ------------------------------------------------------------------ what it finds
def test_it_reads_apts_list_and_ignores_anything_that_is_not_a_package(helper):
    found = helper.upgradable(LISTING, {"kept-back"})
    assert [(u["name"], u["security"]) for u in found] == [("curl", True), ("linux-image-rpi-v8", True), ("openssl", True), ("nano", False)]
    assert found[2] == {"name": "openssl", "new": "3.5.4-1", "now": "3.5.1-1", "security": True}


def test_the_newest_kernel_is_one_of_the_same_kind(helper):
    installed = ["6.12.9+rpt-rpi-v8", "6.12.62+rpt-rpi-v8", "6.12.70+rpt-rpi-2712"]
    assert helper.newest_kernel(installed, "6.12.47+rpt-rpi-v8") == "6.12.62+rpt-rpi-v8", "62 is newer than 9, and the other is for a Pi 5"
    assert helper.newest_kernel(["6.8.0-51-generic", "6.8.0-101-generic"], "6.8.0-51-generic") == "6.8.0-101-generic"
    assert helper.newest_kernel([], "6.1.0-something") == "6.1.0-something"


# ------------------------------------------------------------------ what it can be told
def test_it_only_installs_what_it_found_for_itself(helper, monkeypatch):
    monkeypatch.setattr(helper, "picture", well)
    state = {}
    helper.begin(state, {"id": "t1", "updates": [{"name": "nano", "new": "99-from-somebody-else"}, {"name": "rootkit"}, "junk", {"name": "--reinstall"}], "restart_by": 5}, helper.upgradable(LISTING, set()))
    assert [(u["name"], u["new"]) for u in state["turn"]["updates"]] == [("nano", "8.4-1")] and state["turn"]["gone"] == ["rootkit"]
    assert any(command[0] == "systemd-run" for command in helper.commands), "apt has a service of its own"


def test_the_names_never_become_options_or_commands(helper, tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"turn": {"updates": [{"name": "nano"}, {"name": "-o=APT::x"}, {"name": "a; reboot"}, {"name": None}]}}))
    helper.apply()
    apt = next(command for command in helper.commands if command[0] == "apt-get")
    assert apt[-2:] == ("--", "nano") and "--only-upgrade" in apt
    assert json.loads((tmp_path / "applied.json").read_text())["code"] == 0 and (tmp_path / "applied.json").stat().st_mode & 0o777 == 0o600


# ------------------------------------------------------------------ one turn, from start to finish
def started(helper, monkeypatch, tmp_path, name="openssl", code=0, restart_by=None):
    """A machine half a minute into its turn, with the installer finished."""
    monkeypatch.setattr(helper, "picture", lambda: well(boot="boot-0"))
    state = {}
    helper.begin(state, {"id": "t1", "updates": [{"name": name}], "restart_by": time.time() + 7200 if restart_by is None else restart_by}, helper.upgradable(LISTING, set()))
    if code is not None:
        (tmp_path / "applied.json").write_text(json.dumps({"code": code, "ended": time.time()}))
    monkeypatch.setattr(helper, "versions", lambda names: {u["name"]: (u["new"], "ii") for u in state["turn"]["updates"]} if code == 0 else {})
    monkeypatch.setattr(helper, "log_entries", lambda state: ([], ""))
    return state


def test_a_turn_with_a_restart(helper, monkeypatch, tmp_path):
    state = started(helper, monkeypatch, tmp_path)
    now = time.time()
    helper.carry_on(state, now + 5)
    assert state["stage"] == "installing", "it's given a moment first"
    helper.carry_on(state, now + 30)
    assert state["stage"] == "restarting" and ("systemctl", "reboot") in helper.commands
    state["before"]["boot"] = "boot-1"          # it hasn't gone down yet
    helper.carry_on(state, now + 40)
    assert state["stage"] == "restarting"
    state["before"]["boot"] = "boot-0"          # it's back
    helper.carry_on(state, now + 90)
    assert state["stage"] == "checking"
    helper.carry_on(state, now + 100)
    assert state["stage"] == "checking", "its services are given time to start"
    helper.carry_on(state, now + 90 + helper.SETTLE)
    assert state["stage"] == "done" and all(check["ok"] for check in state["result"]["checks"].values())


def test_one_that_did_not_go_in_is_not_restarted(helper, monkeypatch, tmp_path):
    state = started(helper, monkeypatch, tmp_path, code=100)
    helper.carry_on(state, time.time() + 30)
    helper.carry_on(state, time.time() + 31)
    assert ("systemctl", "reboot") not in helper.commands and state["stage"] == "done"
    assert not state["result"]["checks"]["in"]["ok"] and "1 of 1 didn't go in: openssl" in state["result"]["checks"]["in"]["why"]


def test_a_power_cut_part_way_through_is_finished_off_and_owned_up_to(helper, monkeypatch, tmp_path):
    state = started(helper, monkeypatch, tmp_path, code=None)
    helper.carry_on(state, time.time() + 30)
    assert ("dpkg", "--force-confold", "--configure", "-a") in helper.commands and state["applied"]["code"] == -1


def test_with_no_time_left_it_does_not_restart_in_working_hours(helper, monkeypatch, tmp_path):
    state = started(helper, monkeypatch, tmp_path, restart_by=1)
    helper.carry_on(state, time.time() + 30)
    helper.carry_on(state, time.time() + 31)
    assert ("systemctl", "reboot") not in helper.commands and state["result"]["restart_left"] is True
    assert state["result"]["checks"]["back"] == {"ok": True, "why": "It still has to restart. There wasn't time", "restarted_at": None, "back_at": None}


# ------------------------------------------------------------------ the checks
def test_a_package_that_is_only_half_installed_did_not_go_in(helper):
    turn = {"updates": [{"name": "nano", "now": "8.3-1", "new": "8.4-1"}]}
    assert helper.went_in(turn, {"nano": ("8.4-1", "ii")})["why"] == "It is the new version"
    assert not helper.went_in(turn, {"nano": ("8.4-1", "iF")})["ok"], "unpacked and not set up"
    assert not helper.went_in(turn, {"nano": ("8.3-1", "ii")})["ok"] and not helper.went_in(turn, {})["ok"]


def test_nothing_is_never_called_everything(helper):
    said = helper.went_in({"updates": [], "gone": ["nano"]}, {})
    assert said["ok"] and said["why"] == "Nothing went in. 1 wasn't offered any more by the time its turn came" and said["items"][0]["after"] == "Not offered any more"
    both = helper.went_in({"updates": [{"name": "nano", "now": "8.3-1", "new": "8.4-1"}], "gone": ["curl", "jq"]}, {"nano": ("8.4-1", "ii")})
    assert both["why"] == "It is the new version. 2 weren't offered any more by the time its turn came" and len(both["items"]) == 3
    assert helper.went_in({"updates": []}, {})["why"] == "Nothing went in. It only had to restart"


def test_a_new_kernel_that_is_not_running_is_noticed(helper, monkeypatch):
    monkeypatch.setattr(helper, "kernels", lambda: ("6.12.47", "6.12.62"))
    turn = {"updates": [{"name": "linux-image-rpi-v8", "now": "1", "new": "2"}]}
    said = helper.went_in(turn, {"linux-image-rpi-v8": ("2", "ii")})
    assert not said["ok"] and "still running 6.12.47" in said["why"]
    assert helper.went_in(turn, {"linux-image-rpi-v8": ("2", "ii")}, restart_left=True)["ok"], "it hasn't had its restart yet"


def test_did_it_come_back(helper, monkeypatch):
    assert helper.came_back({})["why"] == "It didn't need to restart"
    asked = {"restarted_at": 1, "back_at": 2, "before": {"boot": "boot-1"}}
    assert helper.came_back(asked)["why"] == "It was told to restart, and it didn't"
    asked["before"]["boot"] = "boot-0"
    assert helper.came_back(asked)["ok"]
    monkeypatch.setattr(helper, "restart_wanted", lambda: True)
    assert not helper.came_back(asked)["ok"]


@pytest.mark.parametrize("after, words", [
    ({"services": ["cron.service"]}, "A service that was running isn't now: ssh.service"),
    ({"containers": []}, "A container that was running isn't now: till"),
    ({"doors": []}, "2 ports that were open aren't now: 22, 80"),
    ({"failed": ["till.service"]}, "till.service failed to start"),
    ({"free": 2e8}, "Only 200 MB of space is left"),
])
def test_what_stopped_is_named(helper, after, words):
    said = helper.still_well(well(), well(**after))
    assert not said["ok"] and words in said["why"]


def test_what_was_wrong_before_is_not_blamed_on_the_updates(helper):
    before = well(failed=["old-fault.service"], services=["cron.service"])
    assert helper.still_well(before, well(failed=["old-fault.service"], services=["cron.service", "new.service"]))["ok"]


def test_the_log_never_holds_a_password(helper):
    for line in ('connecting with password=hunter22 to db', 'Authorization: Bearer abcdef12345', "api_key = 'sk-12345678'", "authorization: basic abcdef12345", '{"token": "abc123456"}'):
        assert "(taken out)" in helper.clean(line) and not any(secret in helper.clean(line) for secret in ("hunter22", "abcdef12345", "sk-12345678", "abc123456")), line
    assert helper.clean("a\x1b[31mred\x00\n" + "x" * 999).startswith("a [31mred") and len(helper.clean("x" * 999)) == 300


def test_the_log_marks_the_lines_that_matter(helper, tmp_path, monkeypatch):
    (tmp_path / "apply.log").write_text("Reading package lists...\nSetting up nano (8.4-1) ...\nE: Write error - write (28: No space left on device)\n")
    row = json.dumps({"__REALTIME_TIMESTAMP": "1767200000000000", "_SYSTEMD_UNIT": "till.service", "MESSAGE": "can't open the drawer"})
    monkeypatch.setattr(helper, "run", lambda *command, **more: f"not json\n{row}\n" if command[0] == "journalctl" else "")
    lines, whole = helper.log_entries({"installing_at": 1767200000, "applied": {"ended": 1767200100}})
    assert [(line["from"], line["bad"]) for line in lines] == [("till.service", True), ("apt", True), ("apt", False)] and "Reading package lists" in whole


# ------------------------------------------------------------------ asking Box Beacon
def test_it_asks_and_waits_and_starts_only_when_it_is_told(helper, monkeypatch, tmp_path):
    answers, sent = [{"ask_again": 60}, {"turn": {"id": "t9", "updates": [{"name": "nano"}]}}], []
    monkeypatch.setattr(helper, "waiting", lambda: helper.upgradable(LISTING, set()))
    monkeypatch.setattr(helper, "picture", well)
    monkeypatch.setattr(helper, "take_over", lambda: None)
    monkeypatch.setattr(helper, "tell", lambda folder, message, where="": sent.append(message) or answers.pop(0))
    state, seen = {}, {}
    assert helper.once(state, seen) == 60 and not state.get("stage")
    assert len(sent[0]["waiting"]) == 5 and sent[0]["stage"] == "idle"
    assert helper.once(state, seen) == 20 and state["stage"] == "installing" and state["turn"]["id"] == "t9"


def test_it_never_waits_longer_than_ten_minutes_or_asks_all_the_time(helper, monkeypatch):
    monkeypatch.setattr(helper, "take_over", lambda: None)
    for told, waits in ((999999, 600), (0, 60), (1, 5), (None, 60)):
        monkeypatch.setattr(helper, "tell", lambda *_, **__: {"ask_again": told})
        assert helper.once({}, {"looked": time.time()}) == waits


def test_a_newer_helper_has_to_be_the_one_box_beacon_expects(helper, monkeypatch, tmp_path):
    good, asked = b"print('newer')", []

    class Answer:
        """What the official releases would send."""
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def read(self, _most): return good
    monkeypatch.setattr(helper.urllib.request, "urlopen", lambda url, timeout: asked.append(url) or Answer())
    offer = {"version": "1.0.1", "release": "9.9.9", "sha256": hashlib.sha256(good).hexdigest()}
    assert helper.newer_helper({**offer, "sha256": "0" * 64}) is False and not (tmp_path / "updates.py").exists()
    assert helper.message({}, [], 0)["update_problem"]["step"] == "check"
    assert helper.newer_helper(offer) is False, "it's left alone for a day"
    assert helper.newer_helper({**offer, "again": True}) is True and (tmp_path / "updates.py").read_bytes() == good
    assert asked[-1] == "https://raw.githubusercontent.com/Demiwargod/BoxBeacon/refs/tags/v9.9.9/agents/updates/boxbeacon_updates.py"
    for wrong in ({**offer, "version": helper.VERSION}, {**offer, "release": "../../evil/1.0.0"}, {**offer, "version": "latest"}, "1.0.1", None):
        assert helper.newer_helper(wrong) is False


def test_something_slow_to_start_is_given_a_quarter_of_an_hour(helper, monkeypatch, tmp_path):
    state, now = started(helper, monkeypatch, tmp_path), time.time()
    monkeypatch.setattr(helper, "picture", lambda: well(boot="boot-1", containers=[]))
    state.update(stage="checking", restarted_at=now, back_at=now, applied={"code": 0})
    helper.carry_on(state, now + helper.SETTLE + 5)
    assert state["stage"] == "checking", "it may only be slow"
    helper.carry_on(state, now + helper.GIVE_UP + 5)
    assert state["stage"] == "done" and "till" in state["result"]["checks"]["well"]["why"]
