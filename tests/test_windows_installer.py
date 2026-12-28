"""
Installing, updating and removing Box Beacon on Windows, with a pretend Windows.

The real thing is tried on GitHub's Windows machine by tests/real_windows.py.
Here it's the order of things, and above all what happens when something goes wrong.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import __version__
from installer.install import PORTS, Stop
from installer.windows import program, setup_window, steps
from installer.windows.places import Places, version_in
from installer.windows.windows import read_dns_servers, read_router, task_xml
from updater import boxbeacon_update as updater

ROOT = Path(__file__).resolve().parent.parent


class PretendWindows:
    """Remembers what it was asked to do. A version named in `broken` starts, but never answers."""

    def __init__(self, broken: tuple = ()) -> None:
        """A PC with nothing on it."""
        self.broken, self.done, self.running, self.pointed = broken, [], "", ""
        self.administrator, self.alone, self.new_enough, self.public = True, True, True, False
        self.service = self.task = self.firewall = self.app = self.menu = ""
        self.usual = self.now = Places(Path(), Path())
        self.refuses = {}  # what Windows says about a disk, e.g. {"stick": "It's a memory stick."}

    def usual_places(self): return self.usual
    def places_now(self): return self.now
    def remember(self, places): self.now = places
    def forget(self, yours_too): self.now = self.usual if yours_too else Places(self.usual.program, self.now.yours)
    def why_not(self, folder): return next((why for part, why in self.refuses.items() if part in folder.parts), "")
    def protect_program(self, places): self.done.append(("protect program", places.folders()))
    def is_administrator(self): return self.administrator
    def only_one(self): return self.alone
    def is_new_enough(self): return self.new_enough
    def protect(self, places): self.done.append(("protect", places.env.exists(), bool(self.service)))
    def stop_service(self): self.running = ""
    def start_service(self): self.running = self.service
    def point_service_at(self, exe): self.service = exe.parent.name
    def open_firewall(self, exe): self.firewall = exe.parent.name
    def set_task(self, exe): self.task = exe.parent.name
    def list_in_apps(self, places, exe, version): self.app = version
    def remove_task(self): self.task = ""
    def remove_service(self): self.running = self.service = ""
    def close_firewall(self): self.firewall = ""
    def remove_from_start_menu(self): self.menu = ""
    def remove_from_apps(self): self.app = ""
    def add_to_start_menu(self, address, icon): self.menu = address
    def router(self): return "192.168.1.1"
    def dns_servers(self): return ["192.168.1.1", "192.168.1.3", "192.168.1.4"]
    def on_public_network(self): return self.public
    def delete_later(self, file): self.done.append(("delete later", file.name))


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """A PC, its folders, and a way to install a version on it."""
    windows, usual = PretendWindows(), Places(tmp_path / "Program Files" / "Box Beacon", tmp_path / "ProgramData" / "BoxBeacon")
    usual.program.parent.mkdir()
    windows.usual = windows.now = usual
    monkeypatch.setattr(steps, "is_answering", lambda port, version, seconds: version_in(windows.running) == version and version not in windows.broken)
    monkeypatch.setattr(steps, "answers", lambda address, port: address != "192.168.1.4")
    monkeypatch.setattr(steps, "choose_ports", lambda: {name: usual for name, (usual, _) in PORTS.items()})

    def install(version: str, places: Places | None = None, **more):
        """Put a version on it."""
        places = places or windows.now
        file = tmp_path / f"{version}.zip"
        with zipfile.ZipFile(file, "w") as packed:
            packed.writestr("BoxBeacon.exe", version)
            packed.writestr("_internal/config/config.example.yaml", "# everything")
        setup = tmp_path / "BoxBeacon-Setup.exe"
        setup.write_text(f"setup {version}")
        return steps.install(windows, places, file, version, setup=setup, **more)

    windows.install, windows.places = install, usual
    return windows


def folders(pc) -> list[str]:
    """The versions in Program Files."""
    return [folder.name for folder in pc.places.folders()]


# ------------------------------------------------------------------ installing
def test_a_new_pc(pc):
    told = []
    ready = pc.install("2.5.0", tell=told.append)
    assert told == [1, 2, 3, 4, 5]
    assert (pc.running, pc.task, pc.firewall, pc.app, pc.menu) == ("2.5.0", "2.5.0", "2.5.0", "2.5.0", "http://localhost:8080")
    env = updater.read_env(pc.places.env)
    assert ready.name == "admin" and ready.password == env["UI_PASSWORD"] and len(ready.password) == 19
    assert re.fullmatch("[0-9a-f]{64}", env["AGENT_TOKEN"]) and env["BOXBEACON_PORT"] == "8080"
    config = (pc.places.config / "config.yaml").read_text()
    assert "host: 192.168.1.1," in config and "host: 192.168.1.3, port: 53" in config
    assert "192.168.1.4" not in config and "docker" not in config  # one DNS server doesn't answer, and there's no Docker here
    assert pc.places.kept_setup.read_text() == "setup 2.5.0" and (pc.places.config / "config.example.yaml").exists()


def test_nobody_else_can_read_the_password_even_for_a_moment(pc):
    pc.install("2.5.0")
    # Both folders were closed while they were empty, and the service was there by then, because Windows doesn't know its account before.
    assert pc.done[:2] == [("protect program", []), ("protect", False, True)]


def test_every_setting_it_writes_is_one_box_beacon_has():
    """So that the Windows settings file can't fall behind the one for Docker."""
    names = set(re.findall(r"^([A-Z_]+)=", steps.ENV, re.MULTILINE))
    assert names == set(updater.read_env(ROOT / ".env.example")) - {"TZ", "CLOUDFLARE_TUNNEL_TOKEN", "CF_ACCESS_TEAM_DOMAIN", "CF_ACCESS_AUD"}


def test_a_port_thats_taken_is_mentioned(pc, monkeypatch):
    monkeypatch.setattr(steps, "choose_ports", lambda: {**{name: usual for name, (usual, _) in PORTS.items()}, "BOXBEACON_PORT": 8090})
    ready = pc.install("2.5.0")
    assert ready.here == "http://localhost:8090" and "using 8080, so Box Beacon uses 8090" in ready.notes[0]


def test_a_public_network_is_mentioned(pc):
    pc.public = True
    assert "Private network" in pc.install("2.5.0").notes[0]


@pytest.mark.parametrize("what, words", [("administrator", "administrator"), ("alone", "already"), ("new_enough", "Windows 10")])
def test_it_stops_before_changing_anything(pc, what, words):
    setattr(pc, what, False)
    with pytest.raises(Stop, match=words):
        pc.install("2.5.0")
    assert not pc.places.program.exists() and not pc.places.yours.exists() and not pc.service


def test_no_room(pc, monkeypatch):
    monkeypatch.setattr(steps, "ROOM_NEEDED", 10 ** 18)
    with pytest.raises(Stop, match="Make some room"):
        pc.install("2.5.0")


def test_a_folder_that_leads_somewhere_else_is_refused(pc, tmp_path):
    """Our permissions would land on the folder it leads to, which could be one of Windows' own."""
    (tmp_path / "ProgramData").mkdir()
    (tmp_path / "elsewhere").mkdir()
    pc.places.yours.symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    with pytest.raises(steps.NotStarted, match="leads to a different folder"):
        pc.install("2.5.0")
    assert not pc.done


def test_a_first_version_that_doesnt_start_leaves_windows_as_it_was(pc):
    pc.broken = ("2.5.0",)
    with pytest.raises(Stop, match=r"(?s)didn't start answering.*boxbeacon\.log"):
        pc.install("2.5.0")
    assert not (pc.service or pc.task or pc.firewall or pc.app or pc.places.in_use())
    password = updater.read_env(pc.places.env)["UI_PASSWORD"]
    pc.broken = ()
    assert pc.install("2.5.0").password == password  # trying again carries on with the same settings


# ------------------------------------------------------------------ the window
@pytest.fixture
def window():
    """The installer's window with nothing on the screen. It keeps the buttons it was given."""
    class Button:
        """Remembers how it was made, and which keys press it."""

        def __init__(self, _where, **how):
            """One more button."""
            self.how, self.keys = how, {}
            window.made.append(self)

        def pack(self, **_): pass
        def focus_set(self): pass
        def bind(self, key, press): self.keys[key] = press

    window = object.__new__(setup_window.Window)
    window.tk, window.foot, window.size, window.face, window.made, window.said = SimpleNamespace(Button=Button), None, 1, "Segoe UI", [], []
    window.places = Places(Path("program"), Path("yours"))
    window.fresh = window.words = lambda text, *_, **__: window.said.append(text)
    return window


def test_enter_presses_the_gold_button(window):
    """It used to press the first one, so pressing Enter twice on a PC that had Box Beacon would remove it."""
    pressed = []
    window.buttons(*((name, lambda name=name: pressed.append(name)) for name in ("Remove", "Close", "Put it right")))
    gold = [button for button in window.made if button.how["bg"] == setup_window.GOLD]
    assert [button.how["text"] for button in gold] == ["Put it right"]
    gold[0].keys["<Return>"](None)
    assert pressed == ["Put it right"]


@pytest.mark.parametrize("before, heading, gold", [("", "Watch your whole network from this PC", "Install"), ("0.0.1", f"Update Box Beacon to {__version__}", "Update"),
                                                   (__version__, f"Box Beacon {__version__} is on this PC", "Put it right"), ("99.0.0", "This PC has a newer Box Beacon", "Close")])
def test_the_first_page_says_what_it_will_do(window, before, heading, gold):
    window.show_start(before)
    assert window.said[0] == heading and window.made[0].how["text"] == gold


# ------------------------------------------------------------------ choosing where
def test_somewhere_else(pc, tmp_path):
    chosen = Places(tmp_path / "D" / "Apps" / "Box Beacon", tmp_path / "E" / "Box Beacon data")
    first = pc.install("2.5.0", chosen)
    assert pc.now == chosen and chosen.exe("2.5.0").exists() and chosen.env.exists() and not pc.places.program.exists()
    assert pc.install("2.6.0").password == first.password and chosen.in_use() == "2.6.0"  # an update finds it by itself
    steps.remove(pc, chosen, everything=False)
    assert pc.now == Places(pc.places.program, chosen.yours) and not chosen.program.exists() and chosen.program.parent.exists()
    assert pc.install("2.6.0").password == first.password  # the program where it usually goes, and the settings where they were
    steps.remove(pc, pc.now, everything=True)
    assert pc.now == pc.places and not chosen.yours.exists()


def test_it_cant_be_moved_while_its_here(pc, tmp_path):
    pc.install("2.5.0")
    with pytest.raises(steps.NotStarted, match="can't be moved while it's installed"):
        pc.install("2.6.0", Places(tmp_path / "D" / "Box Beacon", pc.places.yours))
    steps.remove(pc, pc.places, everything=False)
    with pytest.raises(steps.NotStarted, match="from last time are in"):
        pc.install("2.6.0", Places(pc.places.program, tmp_path / "D" / "Box Beacon data"))
    assert not (tmp_path / "D").exists()


@pytest.mark.parametrize("where, words", [
    ("stick/Box Beacon", "memory stick"), ("full/Box Beacon", "something in it already"), ("link/Box Beacon", "leads to a different folder"),
    ("a file", "something in it already"), ("ProgramData/BoxBeacon/Box Beacon", "inside the other")])
def test_folders_it_cant_use(pc, tmp_path, where, words):
    """Nobody's files are ever in a folder that removing Box Beacon would delete."""
    pc.refuses = {"stick": "It's a memory stick."}
    (tmp_path / "full" / "Box Beacon").mkdir(parents=True)
    (tmp_path / "full" / "Box Beacon" / "holiday.jpg").write_text("a beach")
    (tmp_path / "a file").write_text("not a folder")
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    with pytest.raises(steps.NotStarted, match=words):
        pc.install("2.5.0", Places(tmp_path / where, pc.places.yours))
    assert not pc.done and not pc.service and (tmp_path / "full" / "Box Beacon" / "holiday.jpg").exists()


def test_trying_again_after_it_didnt_start_somewhere_else(pc, tmp_path):
    """The folder isn't empty by then, but what's in it is ours."""
    chosen, pc.broken = Places(tmp_path / "D" / "Box Beacon", tmp_path / "D" / "Box Beacon data"), ("2.5.0",)
    with pytest.raises(Stop, match="didn't start answering"):
        pc.install("2.5.0", chosen)
    pc.broken = ()
    assert pc.install("2.5.0", chosen).version == "2.5.0"


@pytest.mark.parametrize("step", ["protect", "protect_program", "router"])
def test_windows_refusing_something_on_a_new_pc_leaves_no_service(pc, step):
    def refuses(*_):
        """Windows says no."""
        raise OSError(5, "Access is denied.")

    setattr(pc, step, refuses)
    with pytest.raises(OSError, match="Access is denied"):
        pc.install("2.5.0")
    assert not (pc.service or pc.task or pc.firewall or pc.app)


def test_the_words_it_understands(pc, tmp_path):
    now = pc.places
    assert setup_window.wanted(["/quiet"], now) == now
    assert setup_window.wanted(["/quiet", f"/folder={tmp_path}/Apps", f'/DATA={tmp_path}/Data/"'], now) == Places(tmp_path / "Apps" / "Box Beacon", tmp_path / "Data" / "Box Beacon data")
    assert setup_window.wanted([f"--folder={tmp_path}/box beacon", "/data="], now) == Places(tmp_path / "box beacon", now.yours)


def test_a_folder_it_was_refused_is_left_alone(pc, tmp_path, monkeypatch):
    """Not even a log goes in somebody else's folder. It says why in the Temp folder instead."""
    monkeypatch.setattr(setup_window.tempfile, "gettempdir", lambda: str(tmp_path / "Program Files"))
    theirs = tmp_path / "D" / "Box Beacon"
    theirs.mkdir(parents=True)
    (theirs / "holiday.jpg").write_text("a beach")
    assert setup_window.quietly(pc, Places(theirs, pc.places.yours), removing=False, everything=False) == 1
    assert [one.name for one in theirs.iterdir()] == ["holiday.jpg"]
    assert "something in it already" in (tmp_path / "Program Files" / "BoxBeacon-Setup.log").read_text()


# ------------------------------------------------------------------ updating
def test_an_update_keeps_the_settings_and_the_history(pc):
    first = pc.install("2.5.0")
    (pc.places.data / "history.db").write_text("a year of it")
    second = pc.install("2.6.0")
    assert second.password == first.password and (pc.places.data / "history.db").read_text() == "a year of it"
    assert (pc.running, pc.task, pc.firewall, pc.app, pc.places.in_use()) == ("2.6.0",) * 5
    assert folders(pc) == ["2.5.0", "2.6.0"]  # the updater that started this may still be running from the old one
    steps.clear_old(pc.places)
    assert folders(pc) == ["2.6.0"]


def test_an_update_that_doesnt_start_is_undone(pc):
    pc.install("2.5.0")
    pc.broken = ("2.6.0",)
    with pytest.raises(Stop, match="2.6.0 didn't work here .* so Box Beacon 2.5.0 was put back and is running"):
        pc.install("2.6.0")
    assert (pc.running, pc.task, pc.firewall, pc.app, pc.places.in_use()) == ("2.5.0",) * 5


def test_windows_refusing_something_halfway_is_undone_too(pc, monkeypatch):
    pc.install("2.5.0")
    real = pc.set_task

    def refuses(exe):
        """The new version's task can't be made."""
        if exe.parent.name == "2.6.0":
            raise OSError(5, "Access is denied.")
        real(exe)

    pc.set_task = refuses
    with pytest.raises(Stop, match=r"\(Access is denied\), so Box Beacon 2.5.0 was put back and is running"):
        pc.install("2.6.0")
    assert pc.running == pc.task == "2.5.0"


def test_an_older_installer_changes_nothing(pc):
    pc.install("2.6.0")
    with pytest.raises(Stop, match="newer than this installer"):
        pc.install("2.5.0")
    assert pc.running == "2.6.0" and folders(pc) == ["2.6.0"]


def test_putting_the_same_version_in_again(pc):
    """The one that's there is running, so Windows wouldn't let us write over it."""
    pc.install("2.5.0")
    pc.places.exe("2.5.0").write_text("damaged")
    assert pc.install("2.5.0").version == "2.5.0"
    assert pc.running == "2.5.0-2" and pc.app == "2.5.0" and pc.places.exe("2.5.0-2").read_text() == "2.5.0"


def test_a_version_in_use_isnt_half_deleted(pc, monkeypatch):
    pc.install("2.5.0")
    pc.install("2.6.0")
    monkeypatch.setattr(Path, "rename", lambda self, target: (_ for _ in ()).throw(PermissionError("in use")))
    steps.clear_old(pc.places)
    assert pc.places.exe("2.5.0").exists()


def test_looking_for_updates_leaves_someone_installing_by_hand_alone(github):
    """It looks every five minutes, and a new version is there for half a minute before it's the one in use."""
    github.release["tag_name"] = "v2.5.0"  # nothing new
    for name in ("2.4.0", "2.6.0", "2.7.0.coming"):
        (github.places.program / name).mkdir()
    os.utime(github.places.program / "2.4.0", (1, 1))  # that one has been there for years
    assert program.update(github.places) == 0
    assert folders(github) == ["2.5.0", "2.6.0", "2.7.0.coming"]


def test_leftovers_of_a_power_cut_are_cleared(pc):
    pc.install("2.5.0")
    for name in ("2.6.0.coming", "2.4.0.going", "downloads", "my notes"):
        (pc.places.program / name).mkdir()
    steps.clear_old(pc.places)
    assert sorted(one.name for one in pc.places.program.iterdir() if one.is_dir()) == ["2.5.0", "downloads", "my notes"]


@pytest.mark.parametrize("name", ["..", "2.5.0/../..", "C:\\Windows", "", "9.9.9"])
def test_a_strange_name_in_current_txt_is_nothing(pc, name):
    pc.install("2.5.0")
    (pc.places.program / "current.txt").write_text(name)
    assert pc.places.in_use() == ""


# ------------------------------------------------------------------ removing
def test_removing_it_keeps_the_history_unless_asked(pc):
    password = pc.install("2.5.0").password
    steps.remove(pc, pc.places, everything=False)
    assert not (pc.running or pc.service or pc.task or pc.firewall or pc.app or pc.menu) and not pc.places.program.exists()
    assert pc.install("2.5.0").password == password
    steps.remove(pc, pc.places, everything=True)
    assert not pc.places.yours.exists()


def test_the_installer_thats_running_goes_afterwards(pc, monkeypatch):
    """Settings → Apps runs our own copy, and Windows won't delete a program while it's running."""
    pc.install("2.5.0")
    real = steps.shutil.rmtree

    def all_but_the_running_one(folder, ignore_errors=False):
        """What Windows does."""
        keep = pc.places.kept_setup.read_bytes()
        real(folder, ignore_errors=ignore_errors)
        pc.places.program.mkdir()
        pc.places.kept_setup.write_bytes(keep)

    monkeypatch.setattr(steps.shutil, "rmtree", all_but_the_running_one)
    steps.remove(pc, pc.places, everything=False)
    assert pc.done[-1] == ("delete later", "BoxBeacon-Setup.exe")


# ------------------------------------------------------------------ the quiet way
def test_quietly_says_how_it_went(pc, tmp_path, monkeypatch):
    with zipfile.ZipFile(tmp_path / "program.zip", "w") as packed:
        packed.writestr("BoxBeacon.exe", "it")
    monkeypatch.setattr(setup_window, "PROGRAM", tmp_path / "program.zip")
    assert setup_window.quietly(pc, pc.places, removing=False, everything=False) == 0
    assert json.loads(pc.places.result.read_text())["ok"] is True
    pc.alone = False
    assert setup_window.quietly(pc, pc.places, removing=False, everything=False) == 1
    result = json.loads(pc.places.result.read_text())
    assert result["ok"] is False and "already" in result["words"] and "already" in (pc.places.program / "setup.log").read_text()


def test_the_log_never_has_the_password(pc, tmp_path, monkeypatch):
    with zipfile.ZipFile(tmp_path / "program.zip", "w") as packed:
        packed.writestr("BoxBeacon.exe", "it")
    monkeypatch.setattr(setup_window, "PROGRAM", tmp_path / "program.zip")
    setup_window.quietly(pc, pc.places, removing=False, everything=False)
    log = (pc.places.program / "setup.log").read_text() + pc.places.result.read_text()
    assert updater.read_env(pc.places.env)["UI_PASSWORD"] not in log and "is running" in log


# ------------------------------------------------------------------ BoxBeacon.exe
def test_the_ports_people_type_are_the_ports_it_opens(pc):
    pc.install("2.5.0")
    text = pc.places.env.read_text().replace("BOXBEACON_WALL_PORT=8082", "BOXBEACON_WALL_PORT=9082")
    pc.places.env.write_text(text + "TZ=Europe/London\n")
    env = program.settings_for_the_app(pc.places)
    assert env["BOXBEACON_WALL_PORT"] == env["BOXBEACON_WALL_LISTEN_PORT"] == "9082" and env["BOXBEACON_AGENT_LISTEN_PORT"] == "8443"
    assert env["BOXBEACON_DATA_DIR"] == str(pc.places.data) and "TZ" not in env


def test_the_log_starts_again_before_it_gets_too_big(tmp_path, monkeypatch):
    monkeypatch.setattr(program, "LOG_LIMIT", 100)
    log = program.LogFile(tmp_path / "logs" / "boxbeacon.log")
    print("one", "two", file=log)
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d  one two\n", (tmp_path / "logs" / "boxbeacon.log").read_text())  # one time to a line
    for number in range(20):
        print("line", number, file=log)
    assert sorted(file.name for file in (tmp_path / "logs").iterdir()) == ["boxbeacon.log", "boxbeacon.log.old"]
    assert (tmp_path / "logs" / "boxbeacon.log").stat().st_size < 200


def test_a_log_that_cant_be_written_never_stops_box_beacon(tmp_path, monkeypatch):
    """Everything says what went wrong with print(), so if that failed as well, the watching would stop."""
    log = program.LogFile(tmp_path / "boxbeacon.log")
    print("long enough to start a new one", file=log)

    def refuses(*_):
        """Windows won't rename a file that something else has open."""
        raise PermissionError(13, "another program is using this file")

    with monkeypatch.context() as backup:
        backup.setattr(program, "LOG_LIMIT", 10)
        backup.setattr(program.os, "replace", refuses)
        print("while a backup reads it", file=log)
    assert "while a backup reads it" in log.path.read_text()

    class FullDisk(io.StringIO):
        """Nothing more fits on it."""

        def write(self, _text):
            """No room."""
            raise OSError(28, "No space left on device")

    log.file.close()
    log.file = FullDisk()
    print("nobody will read this", file=log)
    log.file.close()
    print("there's room again", file=log)
    assert "there's room again" in log.path.read_text()


SETUP = b"the installer of 2.6.0"
RELEASE = {"tag_name": "v2.6.0", "html_url": "https://example.com/v2.6.0", "assets": [
    {"name": "BoxBeacon-Setup.exe", "state": "uploaded", "browser_download_url": "https://example.com/setup", "digest": "sha256:" + hashlib.sha256(SETUP).hexdigest()}]}


@pytest.fixture
def github(pc, monkeypatch):
    """A PC with 2.5.0, a GitHub with 2.6.0, and a dashboard that writes down what it's told."""
    pc.install("2.5.0")
    pc.release, pc.sent, pc.told, pc.ran = json.loads(json.dumps(RELEASE)), SETUP, [], []

    def dashboard(_port, _token, method, _path, body=None):
        """Answer as the dashboard would."""
        if method == "POST":
            pc.told.append(body)
            return {}
        return {"version": version_in(pc.running), "auto_update": True, "check_now": True, "update_now": False}

    def run(command, **_):
        """What Setup does when it's run quietly."""
        assert Path(command[0]).read_bytes() == SETUP
        pc.ran.append(command[1:])
        try:
            pc.install("2.6.0")
            result = {"ok": True, "words": ""}
        except Stop as why:
            result = {"ok": False, "words": str(why)}
        pc.places.result.write_text(json.dumps(result))

    monkeypatch.setattr(program, "ask", lambda address: pc.release)
    monkeypatch.setattr(program.urllib.request, "urlopen", lambda request, timeout: io.BytesIO(pc.sent))
    monkeypatch.setattr(program.subprocess, "run", run)
    monkeypatch.setattr(updater, "call_dashboard", dashboard)
    return pc


def test_it_updates_itself(github):
    assert program.update(github.places) == 0
    assert github.running == "2.6.0" and github.ran == [["/quiet"]]
    assert [f"{t['step']:.0f}/{t['steps']} {t['step_name']}" for t in github.told[:-1]] == ["1/3 Downloading", "2/3 Installing", "3/3 Checking"]
    assert github.told[-1]["state"] == "updated" and "v2.6.0" in github.told[-1]["message"]
    os.utime(github.places.program / "2.5.0", (1, 1))  # it was put there long ago
    program.update(github.places)
    assert github.told[-1]["state"] == "up_to_date" and folders(github) == ["2.6.0"] and len(github.ran) == 1


def test_a_version_that_fails_is_only_tried_once(github):
    github.broken = ("2.6.0",)
    assert program.update(github.places) == 1
    assert github.told[-1]["state"] == "failed" and "2.5.0 was put back" in github.told[-1]["message"] and github.running == "2.5.0"
    program.update(github.places)
    assert github.told[-1]["state"] == "update_available" and len(github.ran) == 1


@pytest.mark.parametrize("change", ["file", "digest", "none"])
def test_a_file_that_isnt_the_published_one_is_never_run(github, change):
    if change == "file":
        github.sent = b"something else"
    else:
        github.release["assets"][0]["digest"] = "sha256:" + "0" * 64 if change == "digest" else None
    assert program.update(github.places) == 1
    assert not github.ran and github.running == "2.5.0" and github.told[-1]["state"] == "error"
    assert not list(github.places.program.glob("downloads/*"))


@pytest.mark.parametrize("assets", [[], [{"name": "BoxBeacon-Setup.exe", "state": "starter", "browser_download_url": "x"}], [{"name": "other.zip"}]])
def test_a_release_waits_until_its_windows_installer_is_there(github, assets):
    github.release["assets"] = assets
    assert program.update(github.places) == 0
    assert github.told[-1]["state"] == "up_to_date" and not github.ran


def test_an_installer_that_dies_is_told_as_a_failure(github, monkeypatch):
    monkeypatch.setattr(program.subprocess, "run", lambda command, **_: None)
    assert program.update(github.places) == 1
    assert github.told[-1]["state"] == "failed" and "stopped halfway" in github.told[-1]["message"]


# ------------------------------------------------------------------ what Windows says
def test_reads_the_router_in_any_language():
    said = ("Aktive Routen:\r\n     Netzwerkziel    Netzwerkmaske          Gateway    Schnittstelle Metrik\r\n"
            "          0.0.0.0          0.0.0.0      192.168.1.1     192.168.1.20     25\r\n        127.0.0.0        255.0.0.0   Auf Verbindung         127.0.0.1    331\r\n")
    assert read_router(said) == "192.168.1.1" and read_router("nothing") == ""


def test_reads_the_dns_servers():
    said = ('Configuration for interface "Ethernet"\r\n    DNS servers configured through DHCP:  192.168.1.3\r\n                                          8.8.8.8\r\n'
            'Configuration for interface "Wi-Fi"\r\n    Statically Configured DNS Servers:    192.168.1.3\r\n                                          10.0.0.53\r\n')
    assert read_dns_servers(said) == ["192.168.1.3", "10.0.0.53"]


def test_the_updates_task_is_proper_xml():
    import xml.etree.ElementTree as xml

    text = task_xml(Path("C:/Program Files/Box & Beacon/2.5.0/BoxBeacon.exe"))
    task = xml.fromstring(text.partition("?>")[2])
    space = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
    assert Path(task.find(f".//{space}Command").text) == Path("C:/Program Files/Box & Beacon/2.5.0/BoxBeacon.exe") and task.find(f".//{space}Arguments").text == "update"
    assert task.find(f".//{space}Interval").text == "PT5M" and task.find(f".//{space}DisallowStartIfOnBatteries").text == "false"


def test_an_installer_thats_open_doesnt_spoil_an_update(pc, monkeypatch):
    pc.install("2.5.0")
    real = steps.shutil.copyfile

    def all_but_the_open_one(source, target):
        """What Windows does while someone has the kept installer open."""
        if target == pc.places.kept_setup:
            raise PermissionError("in use")
        return real(source, target)

    monkeypatch.setattr(steps.shutil, "copyfile", all_but_the_open_one)
    assert pc.install("2.6.0").version == "2.6.0" and pc.places.kept_setup.read_text() == "setup 2.5.0"
