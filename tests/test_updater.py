"""
Tests for updater/boxbeacon_update.py - the decisions it makes.

Running git and Docker is tried on a real Raspberry Pi. These tests cover the
choices: when to ask GitHub, when to update, and when not to.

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


def test_a_clock_that_was_wrong_does_not_stop_the_checks():
    """After a power cut a Pi can think it's another year until it has asked the internet."""
    assert updater.time_to_check_github(last_check=HOUR * 24 * 365, now=HOUR, check_now=False) is True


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


def test_the_version_it_replaced_is_cleared_away(monkeypatch):
    """Each one left behind is up to 200 MB on an SD card."""
    commands = []
    monkeypatch.setattr(updater, "run_command", lambda *command, timeout=300: commands.append(command) or "")
    monkeypatch.setattr(updater, "edited_files", lambda: [])
    monkeypatch.setattr(updater, "version_inside", lambda tag: tag.lstrip("v"))
    monkeypatch.setattr(updater, "wait_until_running", lambda port, version: True)
    updater.update_to("v9.9.9", "8080")
    # The second name it had during the update goes first, then anything of Box Beacon's without a name, by the label its Dockerfile gives it.
    about_images = [c for c in commands if c[:2] == ("docker", "image")]
    assert about_images[-2] == ("docker", "image", "rm", updater.KEPT_IMAGE)
    assert about_images[-1] == ("docker", "image", "prune", "--force", "--filter", f"label={updater.IMAGE_LABEL}")
    assert f"\nLABEL {updater.IMAGE_LABEL}=" in (SCRIPT.parent.parent / "Dockerfile").read_text()


@pytest.mark.parametrize("running, newer, fetches", [(True, True, True), (True, False, True), (False, False, True), (True, True, False)])
def test_a_tunnel_in_use_is_brought_up_to_date_too(monkeypatch, capsys, running, newer, fetches):
    """It faces the internet, and nothing else updates it. One that isn't in use must not be started."""
    did, image = [], ["sha256:old"]

    def docker(*command, timeout=300):
        """Answer as Docker would."""
        if "ps" in command:
            return "abc123" if running else ""
        if "inspect" in command:
            return image[-1]
        if "pull" in command and not fetches:
            raise RuntimeError("docker compose pull failed: no internet")
        if command[:2] != ("docker", "image") or "rm" in command:
            did.append(command[-1] if "rm" in command else "pull" if "pull" in command else "up")
        if "up" in command and newer:
            image.append("sha256:new")
        return ""

    monkeypatch.setattr(updater, "run_command", docker)
    updater.update_tunnel()
    assert did == ([] if not running or not fetches else ["pull", "up", "sha256:old"] if newer else ["pull", "up"])
    assert ("carries on as it was" in capsys.readouterr().out) is not fetches


def test_no_internet_halfway_through_is_told_and_tried_again(monkeypatch, tmp_path):
    """The download failing used to stop the updater dead, and Settings said "Step 1 of 4" for ever."""
    told = []

    def dashboard(_port, _token, method, _path, body=None):
        """Answer as the dashboard would."""
        if method == "GET":
            return {"version": "1.0.0", "auto_update": True, "check_now": False, "update_now": False}
        told.append(body)
        return {}

    def fetch_fails(*command, timeout=300):
        """git can't reach GitHub."""
        if "fetch" in command:
            raise RuntimeError("git fetch --tags failed: Could not resolve host: github.com")
        return ""

    (tmp_path / ".env").write_text("AGENT_TOKEN=abc\n")
    monkeypatch.setattr(updater, "FOLDER", tmp_path)
    monkeypatch.setattr(updater, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(updater, "newest_release", lambda: ("v2.0.0", "https://example.com"))
    monkeypatch.setattr(updater, "call_dashboard", dashboard)
    monkeypatch.setattr(updater, "run_command", fetch_fails)
    assert updater.run() == 1
    assert told[-1]["state"] == "error" and "tries again" in told[-1]["message"] and "Could not resolve host" in told[-1]["message"]
    assert updater.read_state()["failed"] == ""  # the version itself is fine, so the next visit has another go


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


def on_a_pretend_pi(monkeypatch, works, fails=()):
    """Pretend git and Docker work, apart from commands holding all the words of one of `fails`. Returns the list of what was run.

    `works(version)` says whether a version starts answering.
    """
    ran = []

    def run(*command, timeout=300):
        """Note a command, and fail it if it's one that should."""
        ran.append(" ".join(command))
        if any(all(word in command for word in words) for words in fails):
            raise RuntimeError(f"{' '.join(command[:3])} failed")
        return "abc123" if "rev-parse" in command else ""

    monkeypatch.setattr(updater, "run_command", run)
    monkeypatch.setattr(updater, "edited_files", lambda: [])
    monkeypatch.setattr(updater, "version_inside", lambda tag: tag.lstrip("v"))
    monkeypatch.setattr(updater, "wait_until_running", lambda port, version: works(version))
    return ran


def test_an_update_is_built_on_the_newest_python_there_is(monkeypatch):
    """Without --pull, Docker carries on with the one from the day Box Beacon was first installed, holes and all."""
    ran = on_a_pretend_pi(monkeypatch, works=lambda version: True)
    assert updater.update_to("v9.9.9", "8080")[0] == "updated"
    assert "docker compose build --pull" in ran and "docker compose build" not in ran


def test_an_update_still_works_when_docker_hub_cannot_be_reached(monkeypatch):
    ran = on_a_pretend_pi(monkeypatch, works=lambda version: True, fails=[("--pull",)])
    assert updater.update_to("v9.9.9", "8080")[0] == "updated"
    assert ran.index("docker compose build --pull") < ran.index("docker compose build") < ran.index("docker compose up -d --remove-orphans")


def test_going_back_needs_nothing_built_or_downloaded(monkeypatch):
    ran = on_a_pretend_pi(monkeypatch, works=lambda version: version == "1.0.0")
    assert updater.update_to("v9.9.9", "8080", current="1.0.0")[0] == "failed"
    kept, put_back = ran.index("docker image tag boxbeacon:latest boxbeacon:before"), ran.index("docker image tag boxbeacon:before boxbeacon:latest")
    assert kept < ran.index("docker compose build --pull") < put_back and not any("build" in command for command in ran[put_back:])
    assert ran[put_back - 1].endswith("checkout --quiet abc123") and ran[put_back + 1] == "docker compose up -d --remove-orphans"


def test_going_back_builds_it_again_if_it_could_not_be_kept(monkeypatch):
    ran = on_a_pretend_pi(monkeypatch, works=lambda version: version == "1.0.0", fails=[("image", "tag")])
    assert updater.update_to("v9.9.9", "8080", current="1.0.0")[0] == "failed"
    assert ran[-4:-2] == ["docker compose build", "docker compose up -d --remove-orphans"]


def test_a_new_version_fetches_its_packages_again():
    """Docker only does a step again when something copied before it has changed, so the version has to be copied first."""
    steps = (SCRIPT.parent.parent / "Dockerfile").read_text()
    assert steps.index("COPY app/__init__.py") < steps.index("RUN pip install")
