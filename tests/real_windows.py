"""
Test 1 on a real Windows computer: BoxBeacon-Setup.exe installed, updated and removed for real.

GitHub runs this on its Windows machine (.github/workflows/windows-installer.yml),
straight after building the file that people will download. Never run it on a
PC that has a Box Beacon you want to keep: it takes away the one it made.

What it does:
    Makes a second installer from the same code that says it's an older version
    and looks for updates here instead of at GitHub. Then it checks that:
      1. with something else on port 8080, that older one finds another port and starts,
         in the two folders it was asked to use, which ordinary people can't change;
      2. it runs as an account of its own, the password works, nothing opens
         without it, and ordinary people on the PC can't read it;
      3. ping and the list of neighbours work from inside the service;
      4. if Box Beacon stops by itself, Windows starts it again;
      5. a download that isn't the published file is refused, and nothing changes;
      6. the updates task moves it to the real installer's version by itself,
         with the settings and the history as they were;
      7. a version that doesn't start is undone, and the one before is running;
      8. removing it leaves nothing but the settings and history, and putting it back
         carries on with them. Those go too when asked;
      9. every page of the installer's window looks right: pictures of them go in "pictures".

What it needs: dist/BoxBeacon-Setup.exe, made by installer/windows/build.py;
requirements.txt and requirements-windows.txt installed; and an administrator.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import __version__  # noqa: E402 - found once the line above has run
from installer.install import Stop  # noqa: E402
from installer.windows import program, setup_window, steps, windows  # noqa: E402
from installer.windows.places import Places  # noqa: E402
from updater.boxbeacon_update import read_env  # noqa: E402

REAL = ROOT / "dist" / "BoxBeacon-Setup.exe"
OLDER, GITHUB = "0.0.1", 9100
OFFICIAL = "https://api.github.com/repos/Demiwargod/BoxBeacon/releases/latest"
PC, USUAL = windows.Windows(), windows.usual_places()
APPS, DATA = Path("C:/Office apps"), Path("C:/Office data")  # new folders on C:, which everybody can write in until we close ours
PLACES = Places(APPS / "Box Beacon", DATA / "Box Beacon data")


def say(text: str) -> None:
    """One line in GitHub's log."""
    print(f"{time.strftime('%H:%M:%S')}  {text}", flush=True)


def show_logs() -> None:
    """Everything Box Beacon wrote down, for when something's wrong."""
    for log in (Path(tempfile.gettempdir()) / "BoxBeacon-Setup.log", PLACES.program / "setup.log", PLACES.program / "updater.log", PLACES.result, PLACES.data / "logs" / "boxbeacon.log"):
        if log.exists():
            print(f"--- {log}\n{log.read_text(encoding='utf-8', errors='replace')[-6000:]}", flush=True)
    print(command("schtasks", "/Query", "/TN", windows.TASK, "/V", "/FO", "LIST"), flush=True)


def check(what: str, right, more="") -> None:
    """Say how one thing went, and stop with everything known if it went wrong."""
    say(("ok    " if right else "WRONG ") + what + (f": {more}" if more and not right else ""))
    if not right:
        show_logs()
        os._exit(1)


def until(what: str, ready, seconds: int):
    """Wait for something, and return it. Stops the test if it never comes."""
    began = time.time()
    while time.time() - began < seconds:
        found = ready()
        if found:
            say(f"ok    {what} (after {time.time() - began:.0f} s)")
            return found
        time.sleep(2)
    check(what, False, f"not in {seconds} seconds")


def command(*words) -> str:
    """Run something, and return what it said."""
    done = subprocess.run([str(word) for word in words], capture_output=True, text=True, errors="replace")
    return done.stdout + done.stderr


def port() -> str:
    """The dashboard's port."""
    return read_env(windows.places().env).get("BOXBEACON_PORT", "")


def look(path: str, password: str = "", body: dict | None = None) -> tuple[int, dict]:
    """Ask the dashboard something. Returns (200 for yes or 401 for no, the answer)."""
    request = urllib.request.Request(f"http://127.0.0.1:{port()}{path}", data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-Requested-With": "BoxBeacon", "Origin": f"http://127.0.0.1:{port()}"})
    if password:
        request.add_header("Authorization", "Basic " + base64.b64encode(f"admin:{password}".encode()).decode())
    try:
        with urllib.request.urlopen(request, timeout=15) as answer:
            return answer.status, json.loads(answer.read() or b"{}")
    except urllib.error.HTTPError as problem:
        return problem.code, {}
    except OSError:
        return 0, {}


def version() -> str:
    """The version that's answering."""
    return look("/healthz")[1].get("version", "")


def make_older() -> Path:
    """Our own code, saying it's version 0.0.1 and looking for updates here."""
    folder = Path(tempfile.mkdtemp())
    for name in ("app", "agents", "assets", "config", "installer", "updater"):
        shutil.copytree(ROOT / name, folder / name, ignore=shutil.ignore_patterns("__pycache__", "build"))
    shutil.copy(ROOT / "LICENSE", folder)
    for file, old, new in (("app/__init__.py", f'"{__version__}"', f'"{OLDER}"'), ("installer/windows/program.py", OFFICIAL, f"http://127.0.0.1:{GITHUB}/latest")):
        text = (folder / file).read_text(encoding="utf-8")
        check(f"{file} has one place to change", text.count(old) == 1)
        (folder / file).write_text(text.replace(old, new), encoding="utf-8")
    done = subprocess.run([sys.executable, str(folder / "installer/windows/build.py")], capture_output=True, text=True, errors="replace")
    check("an older installer was made", done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:])
    return folder / "dist" / "BoxBeacon-Setup.exe"


class PretendGitHub(http.server.BaseHTTPRequestHandler):
    """The newest release, and its installer."""

    fingerprint = "0" * 64

    def do_GET(self) -> None:
        """Answer one question."""
        if self.path == "/latest":
            file = {"name": "BoxBeacon-Setup.exe", "state": "uploaded", "digest": f"sha256:{self.fingerprint}", "browser_download_url": f"http://127.0.0.1:{GITHUB}/setup"}
            answer = json.dumps({"tag_name": f"v{__version__}", "html_url": "https://example.com", "assets": [file]}).encode()
        else:
            answer = REAL.read_bytes()
        self.send_response(200)
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, *_) -> None:
        """Say nothing."""


def updater_state(password: str) -> dict:
    """What Settings says about updates."""
    return look("/api/settings", password)[1].get("updater", {})


def take_pictures() -> None:
    """Every page of the installer's window, the way Windows draws it."""
    from PIL import ImageGrab

    folder = ROOT / "pictures"
    folder.mkdir(exist_ok=True)
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    for weight in (400, 700):
        ctypes.windll.gdi32.AddFontResourceExW(str(setup_window.PICTURES / f"chakra-petch-{weight}.ttf"), 0x10, 0)
    window = setup_window.Window(PC, USUAL)
    window.start = lambda *_: None
    root = window.root
    root.attributes("-topmost", True)
    ready = steps.Ready(__version__, "http://localhost:8080", "http://192.168.1.20:8080", "admin", "hq7m-wd4k-9xrt-ce3v",
                        ("Something else on this PC is using 8080, so Box Beacon uses 8090.",))
    pages = {"1-start": lambda: window.show_start(""), "1-where": window.show_where, "2-update": lambda: window.show_start("0.0.1"), "3-steps": lambda: (window.install(), window.show_step(4)),
             "4-done": lambda: window.show_done(ready), "5-remove": window.show_remove, "6-failed": lambda: window.show_failed(f"It didn't start. {steps.HELP}\n{PLACES.program}", None)}
    for name, show in pages.items():
        show()
        for _ in range(10):
            root.update()
            time.sleep(0.05)
        left, top = root.winfo_rootx(), root.winfo_rooty()
        try:
            ImageGrab.grab((left, top, left + root.winfo_width(), top + root.winfo_height())).save(folder / f"{name}.png")
        except OSError as problem:  # it opened, but this computer has no screen to take a picture of
            say(f"      no picture of {name}: {problem}")
    check("the window has our typeface", window.face == "Chakra Petch")
    root.destroy()


def main() -> None:
    """All of it, in order."""
    check("there's no Box Beacon here yet", not USUAL.program.exists() and PC.service_state() is None and windows.places() == USUAL)
    check("the installer was built", REAL.exists())
    take_pictures()
    older = make_older()
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", GITHUB), PretendGitHub).serve_forever, daemon=True).start()
    other = http.server.ThreadingHTTPServer(("127.0.0.1", 8080), http.server.SimpleHTTPRequestHandler)

    APPS.mkdir()
    (APPS / "somebody else's.txt").write_text("theirs")
    for bad in ("C:/Windows/System32", f"{windows.known_folder(40)}", "Z:/Apps", "//server/share", "Apps"):
        done = subprocess.run([str(REAL), "/quiet", f"/folder={bad}"], timeout=300)
        check(f"it won't go in {bad}", done.returncode == 1 and not USUAL.program.exists() and PC.service_state() is None)

    began = time.time()
    done = subprocess.run([str(older), "/quiet", f"/folder={APPS}", f"/data={DATA}"], timeout=900)
    check("the older installer did its work", done.returncode == 0)
    say(f"      in {time.time() - began:.0f} seconds")
    other.server_close()
    env = read_env(PLACES.env)
    password = env["UI_PASSWORD"]
    check("it's in the folders it was asked to use", windows.places() == PLACES and PLACES.exe(OLDER).exists() and not USUAL.program.exists(), windows.places())
    check("it stepped over the port that was taken", port() == "8090", port())
    check("it's answering", version() == OLDER, version())
    check("the password works", look("/api/state", password)[0] == 200)
    check("nothing opens without it", look("/api/state")[0] == 401)
    check("it runs as an account of its own", "NT SERVICE\\BoxBeacon" in command("sc", "qc", "BoxBeacon"), command("sc", "qc", "BoxBeacon"))
    allowed = command("icacls", PLACES.env)
    check("ordinary people can't read the password", not re.search(r"\\(Users|Authenticated Users)|Everyone", allowed), allowed)
    allowed = command("icacls", PLACES.exe(OLDER))
    check("and can't change the program", re.search(r"\\Users:\(I\)\(RX\)", allowed) and not re.search(r"Authenticated Users|Everyone|\\Users:.*\((F|M|W)", allowed), allowed)
    rule = command("netsh", "advfirewall", "firewall", "show", "rule", "name=Box Beacon", "verbose")
    check("the firewall lets the office in, and not a café", "Domain,Private" in rule and "Public" not in rule and str(PLACES.exe(OLDER)) in rule, rule)
    check("it's in Settings → Apps", OLDER in command("reg", "query", rf"HKLM\{windows.APPS_LIST}"))
    check("it's in the Start menu", (windows.known_folder(23) / "Box Beacon.url").exists())

    # The service's own account can do very little, so what it can do is asked from inside it.
    config = PLACES.config / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("targets: []", "targets:").replace("targets:", "targets:\n    - { name: Myself, host: 127.0.0.1 }", 1), encoding="utf-8")
    PC.stop_service()
    PC.start_service()
    until("ping works from inside the service", lambda: any(one.get("name") == "Myself" and one.get("status") == "ok" for one in every_device(password)), 120)

    # Ended the way a crash ends it.
    command("taskkill", "/F", "/FI", "SERVICES eq BoxBeacon")
    until("Windows starts it again when it stops by itself", lambda: version() == OLDER, 90)

    before, kept = PLACES.env.read_bytes(), config.read_bytes()
    command("schtasks", "/Run", "/TN", windows.TASK)
    state = until("a file that isn't the published one is refused", lambda: updater_state(password).get("state") == "error" and updater_state(password), 180)
    check("and nothing was changed", "isn't the file" in state["message"] and version() == OLDER, state)

    PretendGitHub.fingerprint = hashlib.sha256(REAL.read_bytes()).hexdigest()
    look("/api/updates/check", password, {})
    command("schtasks", "/Run", "/TN", windows.TASK)
    until(f"it updates itself to {__version__}", lambda: version() == __version__, 420)
    until("and Settings says so", lambda: updater_state(password).get("state") in ("updated", "up_to_date"), 180)
    check("the settings are as they were", (before, kept) == (PLACES.env.read_bytes(), config.read_bytes()))
    check("and so is the password", look("/api/state", password)[0] == 200)
    os.utime(PLACES.program / OLDER, (time.time() - 2 * program.LEAVE_ALONE,) * 2)  # it looks like someone is installing it, as it's this new
    command("schtasks", "/Run", "/TN", windows.TASK)
    until("the old version is cleared away", lambda: [one.name for one in PLACES.folders()] == [__version__], 420)

    with tempfile.TemporaryDirectory() as folder:
        broken = Path(folder) / "program.zip"
        with zipfile.ZipFile(broken, "w") as packed:
            packed.write(r"C:\Windows\System32\where.exe", "BoxBeacon.exe")  # a program that ends at once, and isn't a service
        try:
            steps.install(PC, PLACES, broken, "99.0.0", wait=20)
            check("a version that doesn't start is refused", False)
        except Stop as why:
            check("a version that doesn't start is undone", f"{__version__} was put back and is running" in str(why), str(why))
    check("the one before is answering", version() == __version__)
    check("and is the one Windows starts", f"\\{__version__}\\" in command("sc", "qc", "BoxBeacon"))
    PC.held.Close()  # that was our own turn, and the next one is the installer's

    done = subprocess.run([str(PLACES.kept_setup), "/remove", "/quiet"], timeout=300)
    check("its own copy of the installer removes it", done.returncode == 0)
    until("the program is gone, and the installer with it", lambda: not PLACES.program.exists(), 60)
    left = [what for what, there in (("the service", PC.service_state()), ("the start menu", (windows.known_folder(23) / "Box Beacon.url").exists()),
                                     ("the task", windows.TASK in command("schtasks", "/Query", "/FO", "LIST")),
                                     ("the firewall", "Box Beacon" in command("netsh", "advfirewall", "firewall", "show", "rule", "name=Box Beacon")),
                                     ("the apps list", "Box Beacon" in command("reg", "query", rf"HKLM\{windows.APPS_LIST}"))) if there]
    check("nothing is left in Windows", not left, left)
    check("the settings and history were kept", PLACES.env.exists() and (PLACES.data / "history.db").exists())

    check("and nobody else's file was touched", (APPS / "somebody else's.txt").exists())

    subprocess.run([str(REAL), "/quiet"], timeout=900)
    check("putting it back uses the usual folder, and finds the settings by itself", windows.places() == Places(USUAL.program, PLACES.yours) and USUAL.exe(__version__).exists())
    check("and carries on with the same password", look("/api/state", password)[0] == 200)
    subprocess.run([str(REAL), "/remove", "/quiet", "/everything"], timeout=300)
    until("and it can all be taken away", lambda: not USUAL.program.exists() and not PLACES.yours.exists(), 60)

    subprocess.run([str(REAL), "/quiet"], timeout=900)
    check("on a new PC, both go where they usually do", windows.places() == USUAL and USUAL.env.exists() and USUAL.exe(__version__).exists())
    check("and it's running", version() == __version__, version())
    check("with a new password", look("/api/state", read_env(USUAL.env)["UI_PASSWORD"])[0] == 200 and look("/api/state", password)[0] == 401)
    subprocess.run([str(REAL), "/remove", "/quiet", "/everything"], timeout=300)
    until("and that can be taken away too", lambda: not USUAL.program.exists() and not USUAL.yours.exists(), 60)


def every_device(password: str) -> list[dict]:
    """Every device on the dashboard."""
    return look("/api/state", password)[1].get("devices", [])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # or an arrow in a sentence stops the whole test
    main()
