"""
What installing, updating and removing Box Beacon on Windows do, in order.

    install()    five steps. The same five put Box Beacon on a new computer, move
                 it to a newer version, or put it right if something's broken.
                 A password, a setting or any history that's there is never
                 replaced. If a new version doesn't start, the one before it is
                 put back
    remove()     takes it away, with the settings and history only if asked
    clear_old()  deletes versions that aren't used any more

What uses it: setup_window.py, and program.py for the last one.
What it needs: windows.py for anything that changes Windows. The tests give it a
    pretend Windows, so the order and the going back can be tried anywhere.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from installer.install import PORTS, Stop, answers, choose_ports, make_config, make_password, my_address
from installer.windows.places import Places, version_in
from updater.boxbeacon_update import read_env, version_tuple

STEPS = ("Checking this PC", "Putting Box Beacon in place", "Making your settings", "Starting Box Beacon", "Finishing off")
ROOM_NEEDED = 1024 ** 3   # bytes: two versions, and somewhere for the history to start
START_WAIT = 3 * 60       # seconds a version gets to start answering. The first time, Windows looks through every file
HELP = "If you're stuck, ask us at https://boxbeacon.co.uk/support and send us this file:"

ENV = """# Box Beacon's settings on this PC. The password and the token are secret, so only administrators can open this file.
# After a change, in PowerShell opened as administrator:  Restart-Service BoxBeacon

# What Box Beacon's updater and simple agents say to prove who they are.
AGENT_TOKEN={AGENT_TOKEN}

# The first administrator's name and password.
UI_USERNAME=admin
UI_PASSWORD={UI_PASSWORD}

# The ports it uses: the dashboard, the agents, the wall screen, and the dashboard and the wall screen over https.
BOXBEACON_PORT={BOXBEACON_PORT}
BOXBEACON_AGENT_PORT={BOXBEACON_AGENT_PORT}
BOXBEACON_WALL_PORT={BOXBEACON_WALL_PORT}
BOXBEACON_HTTPS_PORT={BOXBEACON_HTTPS_PORT}
BOXBEACON_WALL_HTTPS_PORT={BOXBEACON_WALL_HTTPS_PORT}

# Secrets that config.yaml can use as ${{NAME}}. Most people never need these.
UNIFI_API_KEY=
HA_TOKEN=
QNAP_PASSWORD=
"""


class NotStarted(Stop):
    """It can't go on, and nothing has been changed yet."""


@dataclass(frozen=True)
class Ready:
    """What someone needs to know at the end."""

    version: str
    here: str            # the address on this PC
    elsewhere: str       # and from any other computer
    name: str
    password: str
    notes: tuple = ()    # anything out of the ordinary, in words


def in_words(problem: Exception) -> str:
    """What went wrong, without the numbers and brackets Windows puts round it."""
    return str(getattr(problem, "strerror", None) or problem).rstrip(".")


# ------------------------------------------------------------------ 1: the PC
def free_room(folder: Path) -> int:
    """How many bytes are free on the disk a folder is on, or will be on once it's made."""
    return shutil.disk_usage(next(one for one in (folder, *folder.parents) if one.exists())).free


def check_where(windows, places: Places) -> None:
    """Stop if Box Beacon can't go in the folders somebody chose.

    It needs both to itself: removing Box Beacon deletes them, and only
    administrators may be able to change what's in them.
    """
    now, usual = windows.places_now(), windows.usual_places()
    if now.in_use() and places != now:
        raise NotStarted(f"Box Beacon is in {now.program}, and its settings and history are in {now.yours}. It can't be moved while it's installed. "
                         "Remove it first, keeping your settings and history, then install it again and choose where the program goes.")
    if now.env.exists() and places.yours != now.yours:
        raise NotStarted(f"Your settings and history from last time are in {now.yours}, and Box Beacon carries on with them there.")
    for folder, fine in ((places.program, (now.program, usual.program)), (places.yours, (now.yours, usual.yours))):
        ours, why = folder in fine, ""
        if not ours:
            why = windows.why_not(folder)
        if not why and any(one.is_symlink() or one.is_junction() for one in ([folder] if ours else [folder, *folder.parents])):
            why = "It leads to a different folder."  # and our permissions would land on that one
        if not why and not ours and folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
            why = "There's something in it already, and Box Beacon needs a folder to itself."
        if why:
            raise NotStarted(f"Box Beacon can't go in {folder}. {why} Choose another one.")
    if places.program.is_relative_to(places.yours) or places.yours.is_relative_to(places.program):
        raise NotStarted("The program, and your settings and history, need a folder each, and neither can be inside the other.")
    for folder in (places.program, places.yours):
        room = free_room(folder)
        if room < ROOM_NEEDED:
            raise NotStarted(f"There's only {room / 1024 ** 3:.1f} GB free for {folder}, and Box Beacon needs {ROOM_NEEDED // 1024 ** 3} GB. "
                             "Make some room or choose another disk, then try again.")


def check(windows, places: Places, version: str) -> None:
    """Stop now, before anything is changed, if it can't go on this PC."""
    if not windows.is_administrator():
        raise NotStarted("Box Beacon needs an administrator to install it. Right-click the file, choose Run as administrator, and try again.")
    if not windows.is_new_enough():
        raise NotStarted("Box Beacon needs Windows 10 or 11, or Windows Server 2016 or newer.")
    if not windows.only_one():
        raise NotStarted("Box Beacon is being installed or updated already. Give it a few minutes, then try again.")
    before = version_in(places.in_use())
    if version_tuple(before) > version_tuple(version):
        raise NotStarted(f"Box Beacon {before} is on this PC, and it's newer than this installer, which has {version}. Nothing was changed.")
    check_where(windows, places)


# ------------------------------------------------------------------ 2: the program
def make_room(windows, places: Places) -> None:
    """Make the program's folder, closed to everyone but administrators before anything is in it, and write down where it is."""
    places.program.mkdir(parents=True, exist_ok=True)
    windows.protect_program(places)
    windows.remember(places)


def unpack(places: Places, program: Path, version: str) -> str:
    """Put this version in a folder of its own, and return the folder's name. Under another name first, so there's never half of one."""
    folder = places.new_folder(version)
    coming = places.program / f"{folder}.coming"
    shutil.rmtree(coming, ignore_errors=True)
    with zipfile.ZipFile(program) as packed:
        packed.extractall(coming)
    for wait in (1, 3, 10, 0):
        try:
            coming.rename(places.program / folder)
            return folder
        except PermissionError:  # a virus checker is still looking through it
            if not wait:
                raise
            time.sleep(wait)
    return folder


# ------------------------------------------------------------------ 3: the settings
def make_settings(windows, places: Places) -> list[str]:
    """Make the folders, .env and config.yaml. Whatever is there already stays as it is. Returns anything worth saying."""
    notes = []
    for folder in (places.yours, places.config, places.data):
        if folder.is_symlink() or folder.is_junction():
            raise Stop(f"{folder} leads to another folder, and Box Beacon needs a real one there. Remove it, then try again.")
        folder.mkdir(parents=True, exist_ok=True)
    windows.protect(places)  # before there's a password to read
    if not places.env.exists():
        ports = choose_ports()
        moved = [name for name, port in ports.items() if port != PORTS[name][0]]
        if moved:
            notes.append(f"Something else on this PC is using {', '.join(str(PORTS[name][0]) for name in moved)}, "
                         f"so Box Beacon uses {', '.join(str(ports[name]) for name in moved)}.")
        write(places.env, ENV.format(AGENT_TOKEN=secrets.token_hex(32), UI_PASSWORD=make_password(), **ports))
    if not (places.config / "config.yaml").exists():
        router = windows.router()
        servers = [address for address in windows.dns_servers() if answers(address, 53)]
        write(places.config / "config.yaml", make_config(router, servers, restart="Restart-Service BoxBeacon   (in PowerShell, opened as administrator)"))
    return notes


def write(path: Path, text: str) -> None:
    """Write a settings file in one go, so a power cut can't leave half of it."""
    coming = path.with_name(path.name + ".coming")
    coming.write_text(text, encoding="utf-8")
    os.replace(coming, path)


# ------------------------------------------------------------------ 4: starting it
def is_answering(port: str, version: str, seconds: float) -> bool:
    """Wait until the dashboard answers, and says it's this version."""
    straight = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never by way of the office's proxy
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            with straight.open(f"http://127.0.0.1:{port}/healthz", timeout=5) as reply:
                if version_tuple(json.loads(reply.read()).get("version", "")) == version_tuple(version):
                    return True
        except (OSError, ValueError):
            pass  # still starting
        time.sleep(1)
    return False


def switch_to(windows, places: Places, folder: str) -> None:
    """Run the version in this folder from now on: the service, the firewall, the updates and Settings → Apps."""
    exe = places.exe(folder)
    windows.stop_service()
    windows.point_service_at(exe)
    windows.open_firewall(exe)
    windows.set_task(exe)
    windows.list_in_apps(places, exe, version_in(folder))
    windows.start_service()


def start(windows, places: Places, folder: str, before: str, wait: float) -> None:
    """Start the new version. If it doesn't answer, put the one before it back."""
    port = read_env(places.env).get("BOXBEACON_PORT") or "8080"
    try:
        switch_to(windows, places, folder)
        problem = "" if is_answering(port, version_in(folder), wait) else "it didn't start answering"
    except Exception as wrong:  # whatever it was, the old one has to come back
        problem = in_words(wrong)
    if not problem:
        places.use(folder)
        return
    log = places.data / "logs" / "boxbeacon.log"
    if not before:
        raise Stop(f"Box Beacon was put in place, but {problem}. {HELP}\n{log}")
    switch_to(windows, places, before)
    back = is_answering(port, version_in(before), wait)
    raise Stop(f"{version_in(folder)} didn't work here ({problem}), so Box Beacon {version_in(before)} was put back"
               f"{' and is running' if back else ', but it is not answering either'}. {HELP}\n{log}")


# ------------------------------------------------------------------ 5: the end
def clear_old(places: Places, *keep: str, older_than: float = 0) -> None:
    """Delete the versions that aren't used any more. One that's still running, such as the updater that started all this, waits until next time.

    With `older_than`, so does one that was put there less than that many
    seconds ago: an installer may be about to start it.
    """
    for folder in places.folders():
        if folder.name in (places.in_use(), *keep):
            continue
        going = folder.with_name(folder.name.removesuffix(".going").removesuffix(".coming") + ".going")
        try:
            if older_than and time.time() - folder.stat().st_mtime < older_than:
                continue
            if folder != going:
                folder.rename(going)  # Windows refuses if anything in it is in use, so there's never half of one left
            shutil.rmtree(going)
        except OSError:
            continue


def finish(windows, places: Places, setup: Path | None, before: str, notes: list[str]) -> Ready:
    """Keep the installer for removing it one day, add it to the Start menu, and gather what there is to say."""
    env = read_env(places.env)
    port = env.get("BOXBEACON_PORT") or "8080"
    here = f"http://localhost:{port}"
    if setup and setup.resolve() != places.kept_setup.resolve():
        try:
            shutil.copyfile(setup, places.kept_setup)
        except OSError:  # someone has the last one open, and that one can remove this version too
            if not places.kept_setup.exists():
                raise
    windows.add_to_start_menu(here, places.exe(places.in_use()))
    clear_old(places, before)
    if windows.on_public_network():
        notes.append("Windows treats this network as a public one, so other computers can't open Box Beacon yet. To change that, open Settings → "
                     "Network & internet, choose your connection, and press Private network.")
    return Ready(version_in(places.in_use()), here, f"http://{my_address()}:{port}", env.get("UI_USERNAME", ""), env.get("UI_PASSWORD", ""), tuple(notes))


def install(windows, places: Places, program: Path, version: str, tell=lambda number: None, setup: Path | None = None, wait: float = START_WAIT) -> Ready:
    """All five steps. `tell` is given the number of each one as it starts."""
    tell(1)
    check(windows, places, version)
    before = places.in_use()
    try:
        tell(2)
        if not before:
            make_room(windows, places)
        folder = unpack(places, program, version)
        tell(3)
        if not before:
            windows.point_service_at(places.exe(folder))  # its account only exists once it does, and the settings are for that account
        notes = make_settings(windows, places)
        example = places.program / folder / "_internal" / "config" / "config.example.yaml"
        if example.exists():
            shutil.copyfile(example, places.config / example.name)  # everything config.yaml can say, for anyone who wants to know
        tell(4)
        start(windows, places, folder, before, wait)
    except Exception:
        if not before:
            take_out(windows)  # or a Box Beacon that doesn't work would start with Windows every day
        raise
    tell(5)
    return finish(windows, places, setup, before, notes)


def take_out(windows) -> None:
    """Take Box Beacon out of Windows itself: the service, the updates, the firewall, the Start menu and Settings → Apps."""
    windows.remove_task()
    windows.remove_service()
    windows.close_firewall()
    windows.remove_from_start_menu()
    windows.remove_from_apps()


def remove(windows, places: Places, everything: bool) -> None:
    """Take Box Beacon away. `everything` is for the settings and the history as well."""
    if not windows.is_administrator():
        raise NotStarted("Box Beacon needs an administrator to remove it. Right-click the file, choose Run as administrator, and try again.")
    if not windows.only_one():
        raise NotStarted("Box Beacon is being installed or updated just now. Give it a few minutes, then try again.")
    take_out(windows)
    if everything and not (places.yours.is_symlink() or places.yours.is_junction()):
        shutil.rmtree(places.yours, ignore_errors=True)
    shutil.rmtree(places.program, ignore_errors=True)
    windows.forget(yours_too=everything)
    if places.kept_setup.exists():  # it's the one that's running now
        windows.delete_later(places.kept_setup)
