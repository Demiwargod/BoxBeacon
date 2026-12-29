"""
BoxBeacon.exe - Box Beacon itself on a Windows computer.

    BoxBeacon.exe service   what Windows starts, as the service called Box Beacon
    BoxBeacon.exe serve     the same without the service, to try it by hand
    BoxBeacon.exe update    one look for a newer version. A task does this every 5 minutes

It has no window. What it says goes to C:\\ProgramData\\BoxBeacon\\data\\logs\\boxbeacon.log,
and what the updater says to C:\\Program Files\\Box Beacon\\updater.log.

What uses it: the Windows service and the updates task, both made by steps.py.
What it needs: the app folder, uvicorn, pywin32, and the settings steps.py made.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
from pathlib import Path

from installer.windows.places import Places
from installer.windows.steps import clear_old
from updater import boxbeacon_update as updater

LATEST = "https://api.github.com/repos/Demiwargod/BoxBeacon/releases/latest"
SETUP = "BoxBeacon-Setup.exe"
UPDATE_STEPS = ("Downloading", "Installing", "Checking")
INSTALL_GUESS = 60              # seconds it usually takes, until there's one to go by
INSTALL_LIMIT = 30 * 60         # and the longest it may
LOG_LIMIT = 5 * 1024 ** 2       # bytes in a log before a new one is started. One old one is kept
LEAVE_ALONE = 60 * 60           # seconds a version's folder is left alone when it's new, as someone may be installing it by hand
PORTS = {"BOXBEACON_AGENT_PORT": 8443, "BOXBEACON_WALL_PORT": 8082, "BOXBEACON_HTTPS_PORT": 8444, "BOXBEACON_WALL_HTTPS_PORT": 8445}


class LogFile:
    """Somewhere for print() to go when there's no window: a file that starts again before it gets too big.

    It never complains. When it can't be written, because the disk is full or a
    backup has it open, what matters is that Box Beacon carries on watching.
    """

    encoding = "utf-8"

    def __init__(self, path: Path) -> None:
        """Carry on at the end of the log that's there."""
        self.path, self.new_line = path, True
        self.turn = threading.RLock()  # several things can have something to say at once
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = path.open("a", encoding="utf-8", errors="replace")

    def write(self, text: str) -> int:
        """Add some words, with the time in front of each line."""
        with self.turn:
            try:
                if self.file.closed or self.file.tell() > LOG_LIMIT:
                    self.start_again()
                for line in text.splitlines(keepends=True):
                    self.file.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + line if self.new_line else line)
                    self.new_line = line.endswith("\n")
                self.file.flush()
            except OSError:
                pass  # there's nowhere left to say so
        return len(text)

    def start_again(self) -> None:
        """Put this log aside and begin a new one. If Windows won't let go of it just then, carry on with this one."""
        self.file.close()
        try:
            os.replace(self.path, self.path.with_name(self.path.name + ".old"))
        except OSError:
            pass
        self.file = self.path.open("a", encoding="utf-8", errors="replace")

    def flush(self) -> None:
        """Nothing is kept back, so there's nothing to do."""

    def isatty(self) -> bool:
        """It isn't a window, so nobody should send it colours."""
        return False


def say_it_in(path: Path) -> None:
    """Send everything that's printed to a log from now on."""
    sys.stdout = sys.stderr = LogFile(path)


# ------------------------------------------------------------------ Box Beacon itself
def settings_for_the_app(places: Places) -> dict[str, str]:
    """What Docker would tell Box Beacon on a Pi: everything in .env, where its folders are, and which ports to open.

    In Docker, the port people type and the port Box Beacon opens can differ.
    Here there's nothing in between, so they're the same.
    """
    env = updater.read_env(places.env)
    env.pop("TZ", None)  # Windows knows the time zone, and gets the time wrong if it's told one this way
    env.update(BOXBEACON_CONFIG=str(places.config / "config.yaml"), BOXBEACON_DATA_DIR=str(places.data), BOXBEACON_ENV_FILE=str(places.env))
    for name, usual in PORTS.items():
        env[name.replace("_PORT", "_LISTEN_PORT")] = env[name] = env.get(name) or str(usual)
    env["BOXBEACON_PORT"] = env.get("BOXBEACON_PORT") or "8080"
    return env


def make_server(places: Places):
    """Box Beacon, ready to run."""
    import uvicorn

    os.environ.update(settings_for_the_app(places))
    from app.main import app  # not before now: it reads those settings as it's loaded

    # Only this PC may say who a visitor really is, which a Cloudflare tunnel on it does. Pages that stay open, such as
    # the wall screen, get five seconds to finish when Box Beacon stops. No page uses web sockets, so none can be opened.
    return uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=int(os.environ["BOXBEACON_PORT"]), proxy_headers=True, forwarded_allow_ips="127.0.0.1", ws="none",
                                         access_log=False, use_colors=False, timeout_graceful_shutdown=5))


def run_service(places: Places) -> None:
    """Answer to Windows: start when it says so, and stop when it says so."""
    import servicemanager
    import win32service
    import win32serviceutil

    class BoxBeacon(win32serviceutil.ServiceFramework):
        """The service. Windows calls these by name."""

        _svc_name_, _svc_display_name_ = "BoxBeacon", "Box Beacon"
        server, stopping = None, False

        def SvcDoRun(self) -> None:
            """Run until told to stop. If Box Beacon stops for any other reason, Windows is left to see that and start it again."""
            try:
                self.server = make_server(places)
                if not self.stopping:
                    self.server.run()
            except BaseException:  # uvicorn leaves with SystemExit when a port is taken
                traceback.print_exc()
            if not self.stopping:
                print("Box Beacon stopped by itself. Windows starts it again in a moment.")
                os._exit(1)

        def SvcStop(self) -> None:
            """Windows is asking it to stop."""
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING, waitHint=20_000)
            self.stopping = True
            if self.server:
                self.server.should_exit = True

        SvcShutdown = SvcStop  # the PC is being switched off

    servicemanager.Initialize()
    servicemanager.PrepareToHostSingle(BoxBeacon)
    servicemanager.StartServiceCtrlDispatcher()


# ------------------------------------------------------------------ updates
def ask(address: str) -> dict:
    """Ask GitHub something."""
    request = urllib.request.Request(address, headers={"Accept": "application/vnd.github+json", "User-Agent": "boxbeacon-updater"})
    with urllib.request.urlopen(request, timeout=20) as reply:
        return json.loads(reply.read())


def find_setup(release: dict) -> tuple[str, str]:
    """Where a release's Windows installer is, and its SHA-256, which is a fingerprint of the file. ("", "") if it hasn't got one yet."""
    for file in release.get("assets", []):
        if file.get("name") == SETUP and file.get("state", "uploaded") == "uploaded":
            return str(file["browser_download_url"]), str(file.get("digest") or "").removeprefix("sha256:")
    return "", ""


def newest_release() -> tuple[str, str]:
    """The newest version that's ready for Windows. Its installer is added some minutes after the release, so until then there's nothing new."""
    release = ask(LATEST)
    return (str(release["tag_name"]), str(release.get("html_url", ""))) if find_setup(release)[0] else ("", "")


def download(address: str, fingerprint: str, path: Path) -> None:
    """Fetch the installer, and only keep it if it's exactly the file that was published."""
    if not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise RuntimeError("GitHub didn't say what its fingerprint should be")
    path.parent.mkdir(parents=True, exist_ok=True)
    coming, seen = path.with_name(path.name + ".coming"), hashlib.sha256()
    with urllib.request.urlopen(urllib.request.Request(address, headers={"User-Agent": "boxbeacon-updater"}), timeout=60) as reply, coming.open("wb") as file:
        while piece := reply.read(1024 ** 2):
            seen.update(piece)
            file.write(piece)
    if seen.hexdigest() != fingerprint:
        coming.unlink()
        raise RuntimeError("what arrived isn't the file that was published")
    os.replace(coming, path)


def install_version(places: Places, tag: str, _port: str, progress, _current: str) -> tuple[str, str, float]:
    """Fetch a release's installer and let it do the rest. It puts the old version back by itself if the new one doesn't start.

    Returns (state, message, seconds) for Settings, the same as on a Pi.
    """
    progress(1, f"Downloading {tag}.")
    release = ask(LATEST)
    if str(release["tag_name"]) != tag:
        raise RuntimeError(f"{release['tag_name']} came out just now")  # so the next visit gets that one
    setup = places.program / "downloads" / SETUP
    download(*find_setup(release), setup)
    progress(2, "Installing the new version. The dashboard drops out for a few seconds.")
    places.result.unlink(missing_ok=True)
    began = time.time()
    subprocess.run([str(setup), "/quiet"], timeout=INSTALL_LIMIT, check=False)
    seconds = time.time() - began
    try:
        result = json.loads(places.result.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        result = {"ok": False, "words": f"The installer stopped halfway. {places.program / 'setup.log'} may say why."}
    progress(3, "Checking how it went.")
    setup.unlink(missing_ok=True)
    return ("updated", f"Updated to {tag}.", seconds) if result.get("ok") else ("failed", str(result.get("words")), seconds)


def update(places: Places) -> int:
    """One visit of the updater: clear away what the last one left, then ask, check, and maybe update."""
    clear_old(places, older_than=LEAVE_ALONE)
    return updater.run(env_file=places.env, state_file=places.program / "updater.json", newest=newest_release, steps=UPDATE_STEPS, guess=INSTALL_GUESS,
                       update=lambda *given: install_version(places, *given))


def main() -> int:
    """Do what the first word says."""
    from installer.windows import windows

    places, what = windows.places(), sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "service":
        say_it_in(places.data / "logs" / "boxbeacon.log")
        run_service(places)
    elif what == "serve":
        make_server(places).run()
    elif what == "update":
        say_it_in(places.program / "updater.log")
        return update(places)
    else:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
