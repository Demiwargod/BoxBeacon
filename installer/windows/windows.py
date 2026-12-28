"""
The things only Windows has, each as one small function with a plain name.

    the places       where Box Beacon goes, and remembering it
    the service      Box Beacon starts with Windows, before anyone signs in. It
                     runs as an account of its own that can do very little
    permissions      who can read the settings and the history
    the firewall     lets the rest of the office open the dashboard, on private
                     and work networks only
    the task         looks for updates every 5 minutes
    the Start menu, and the list in Settings → Apps
    the network      the router and the DNS servers this computer uses

What uses it: steps.py. The tests use a pretend one instead (tests/test_windows_installer.py).
What it needs: Windows, pywin32, and to be run as an administrator.
"""

from __future__ import annotations

import ctypes
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from xml.sax.saxutils import escape

from installer.windows.places import Places

SERVICE, NAME, MAKER, SITE = "BoxBeacon", "Box Beacon", "Demi War Gods Software", "https://boxbeacon.co.uk"
TASK = "Box Beacon Updates"
PLACES_KEY = rf"SOFTWARE\{NAME}"  # where we write down which folders were chosen. Only administrators can change it
APPS_LIST = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{SERVICE}"
SYSTEM, ADMINISTRATORS, EVERYBODY = "*S-1-5-18", "*S-1-5-32-544", "*S-1-5-32-545"  # their numbers, because their names are different in every language
NO_WINDOW = 0x08000000

TASK_XML = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Author>{maker}</Author><Description>Keeps Box Beacon up to date.</Description></RegistrationInfo>
  <Triggers><TimeTrigger><Repetition><Interval>PT5M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
    <StartBoundary>2024-01-01T00:00:00</StartBoundary><Enabled>true</Enabled></TimeTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>S-1-5-18</UserId><RunLevel>HighestAvailable</RunLevel></Principal></Principals>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable><ExecutionTimeLimit>PT1H</ExecutionTimeLimit><Enabled>true</Enabled></Settings>
  <Actions Context="Author"><Exec><Command>{exe}</Command><Arguments>update</Arguments></Exec></Actions>
</Task>
"""


def known_folder(number: int) -> Path:
    """One of Windows' own folders. Asked for by number, because the name in %ProgramData% can be changed by anyone."""
    found = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, number, None, 0, found)
    return Path(found.value)


def usual_places() -> Places:
    """Where it goes if nobody says otherwise: in Program Files (38) and ProgramData (35)."""
    return Places(known_folder(38) / NAME, known_folder(35) / SERVICE)


def places() -> Places:
    """Where Box Beacon is on this computer, or where it would go."""
    import winreg

    usual, found = usual_places(), {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, PLACES_KEY) as key:
            for name in ("Program", "Data"):
                try:
                    found[name] = Path(winreg.QueryValueEx(key, name)[0])
                except FileNotFoundError:
                    pass
    except FileNotFoundError:
        pass
    return Places(found.get("Program", usual.program), found.get("Data", usual.yours))


def tool(name: str) -> str:
    """The whole path of one of Windows' own commands, so that nothing with the same name next to the installer is run instead."""
    found = ctypes.create_unicode_buffer(260)
    ctypes.windll.kernel32.GetSystemDirectoryW(found, 260)
    return str(Path(found.value) / f"{name}.exe")


def run(name: str, *words: str, wrong_is_fine: bool = False) -> str:
    """Run one of Windows' own commands, and return what it said."""
    done = subprocess.run([tool(name), *words], capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    if done.returncode and not wrong_is_fine:
        raise OSError(f"{name} {' '.join(words)}: {(done.stderr or done.stdout).strip()[-500:] or f'error {done.returncode}'}")
    return done.stdout


# ------------------------------------------------------------------ what the words mean (tried in the tests)
def read_router(said: str) -> str:
    """The router's address, from "route print". "" if there isn't one."""
    match = re.search(r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)\s", said, re.MULTILINE)
    return match[1] if match else ""


def read_dns_servers(said: str) -> list[str]:
    """The DNS servers on this network, from what "netsh" says about them in any language."""
    found: list[str] = []
    for address in re.findall(r"(?<![\d.])\d+\.\d+\.\d+\.\d+(?![\d.])", said):
        if re.match(r"10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.", address) and address not in found:
            found.append(address)
    return found


def task_xml(exe: Path) -> str:
    """The updates task, the way Windows wants it written down."""
    return TASK_XML.format(maker=MAKER, exe=escape(str(exe)))


class Windows:
    """This computer."""

    held = None  # what stops two installers running at once, for as long as this one runs

    # -------------------------------------------------------------- the installer itself
    def is_administrator(self) -> bool:
        """Installing changes things for everybody, so it needs one."""
        return bool(ctypes.windll.shell32.IsUserAnAdmin())

    def is_new_enough(self) -> bool:
        """Windows 10 or Windows Server 2016, or anything newer."""
        return sys.getwindowsversion().major >= 10

    def only_one(self) -> bool:
        """True if no other Box Beacon installer is running. This one holds the place until it ends."""
        import win32api
        import win32event
        import winerror

        if self.held:
            return True  # someone pressed Try again
        place = win32event.CreateMutex(None, False, "Global\\BoxBeaconSetup")
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            win32api.CloseHandle(place)
            return False
        self.held = place
        return True

    # -------------------------------------------------------------- the places
    def usual_places(self) -> Places:
        """Where it goes if nobody says otherwise."""
        return usual_places()

    def places_now(self) -> Places:
        """Where it is, or where the settings and history of last time are."""
        return places()

    def why_not(self, folder: Path) -> str:
        """Why Box Beacon can't go in a folder somebody chose, in words. "" if it can."""
        disk, kind = folder.anchor, ctypes.create_unicode_buffer(64)
        if not re.fullmatch(r"[A-Za-z]:\\", disk):
            return "That isn't a folder on this PC."
        if ctypes.windll.kernel32.GetDriveTypeW(disk) != 3:  # 3: fixed. Others are memory sticks, discs and network drives
            return f"{disk} isn't a disk inside this PC, so Box Beacon would stop whenever it's away."
        ctypes.windll.kernel32.GetVolumeInformationW(disk, None, 0, None, None, None, kind, 64)
        if kind.value not in ("NTFS", "ReFS"):
            return f"{disk} is set up as {kind.value or 'something unknown'}, which can't keep the password from other people on this PC. It has to be NTFS."
        for theirs, whose in ((known_folder(36), "Windows itself"), (known_folder(40).parent, "the people who use this PC")):  # 40: C:\Users\somebody
            if folder.is_relative_to(theirs):
                return f"{theirs} belongs to {whose}."
        return "That folder's address is too long for Windows." if len(str(folder)) > 100 else ""

    def remember(self, where: Places) -> None:
        """Write down which folders are used, for the service, the updates and whoever removes it one day."""
        import winreg

        with winreg.CreateKey(winreg.HKEY_LOCAL_MACHINE, PLACES_KEY) as key:
            winreg.SetValueEx(key, "Program", 0, winreg.REG_SZ, str(where.program))
            winreg.SetValueEx(key, "Data", 0, winreg.REG_SZ, str(where.yours))

    def forget(self, yours_too: bool) -> None:
        """Forget where the program was. Where the settings and history are is only forgotten if they're gone too."""
        import winreg

        try:
            if yours_too:
                winreg.DeleteKey(winreg.HKEY_LOCAL_MACHINE, PLACES_KEY)
            else:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, PLACES_KEY, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, "Program")
        except FileNotFoundError:
            pass

    # -------------------------------------------------------------- the service
    def service_state(self) -> int | None:
        """What Windows says the service is doing: 1 is stopped, 4 is running. None if there's no such service."""
        import win32serviceutil
        import winerror

        try:
            return win32serviceutil.QueryServiceStatus(SERVICE)[1]
        except Exception as problem:
            if getattr(problem, "winerror", 0) == winerror.ERROR_SERVICE_DOES_NOT_EXIST:
                return None
            raise

    def point_service_at(self, exe: Path) -> None:
        """Make the service, or change which version it runs. If Box Beacon stops by itself, Windows starts it again."""
        import win32service as ws

        command, account = f'"{exe}" service', f"NT SERVICE\\{SERVICE}"  # an account Windows makes for this service alone, with no password
        manager = ws.OpenSCManager(None, None, ws.SC_MANAGER_ALL_ACCESS)
        try:
            if self.service_state() is None:
                service = ws.CreateService(manager, SERVICE, NAME, ws.SERVICE_ALL_ACCESS, ws.SERVICE_WIN32_OWN_PROCESS, ws.SERVICE_AUTO_START,
                                           ws.SERVICE_ERROR_NORMAL, command, None, 0, None, account, None)
            else:
                service = ws.OpenService(manager, SERVICE, ws.SERVICE_ALL_ACCESS)
                ws.ChangeServiceConfig(service, ws.SERVICE_NO_CHANGE, ws.SERVICE_AUTO_START, ws.SERVICE_NO_CHANGE, command, None, 0, None, None, None, NAME)
            try:
                ws.ChangeServiceConfig2(service, ws.SERVICE_CONFIG_DESCRIPTION, "Watches your network, and shows it on the Box Beacon dashboard.")
                again = [(ws.SC_ACTION_RESTART, 5_000), (ws.SC_ACTION_RESTART, 30_000), (ws.SC_ACTION_RESTART, 60_000)]  # after so many milliseconds
                ws.ChangeServiceConfig2(service, ws.SERVICE_CONFIG_FAILURE_ACTIONS, {"ResetPeriod": 86_400, "RebootMsg": "", "Command": "", "Actions": again})
            finally:
                ws.CloseServiceHandle(service)
        finally:
            ws.CloseServiceHandle(manager)

    def start_service(self) -> None:
        """Start Box Beacon. Whether it answers is looked at separately."""
        import win32serviceutil

        if self.service_state() not in (2, 4):  # 2: it's on its way
            win32serviceutil.StartService(SERVICE)

    def stop_service(self) -> None:
        """Stop Box Beacon, and wait until it has. If it won't, it's ended."""
        import win32serviceutil

        if self.service_state() in (None, 1):
            return
        try:
            win32serviceutil.StopService(SERVICE)
        except Exception:
            pass  # it was on its way already
        for _ in range(60):
            if self.service_state() == 1:
                return
            time.sleep(0.5)
        run("taskkill", "/F", "/FI", f"SERVICES eq {SERVICE}", wrong_is_fine=True)
        time.sleep(2)

    def remove_service(self) -> None:
        """Take the service away."""
        import win32serviceutil

        if self.service_state() is not None:
            self.stop_service()
            win32serviceutil.RemoveService(SERVICE)

    # -------------------------------------------------------------- who can read what
    def protect_program(self, where: Places) -> None:
        """Anybody can read the program, and only administrators can change it. Program Files is like that, but a new folder on D: isn't."""
        run("icacls", str(where.program), "/setowner", ADMINISTRATORS)
        run("icacls", str(where.program), "/reset")
        run("icacls", str(where.program), "/inheritance:r", "/grant:r", f"{SYSTEM}:(OI)(CI)F", f"{ADMINISTRATORS}:(OI)(CI)F", f"{EVERYBODY}:(OI)(CI)RX")

    def protect(self, where: Places) -> None:
        """Only administrators and Box Beacon itself can open the settings and the history, and Box Beacon can only change the history."""
        said = run("sc", "showsid", SERVICE)
        found = re.search(r"S-1-5-80-[\d-]+", said)
        if not found:
            raise OSError(f"sc showsid {SERVICE}: {said.strip()[-300:]}")
        us = f"*{found[0]}"  # the number of the service's own account. Windows only knows it once the service has been made
        run("icacls", str(where.yours), "/setowner", ADMINISTRATORS)
        run("icacls", str(where.yours), "/reset")  # nothing that was let in before
        run("icacls", str(where.yours), "/inheritance:r", "/grant:r", f"{SYSTEM}:(OI)(CI)F", f"{ADMINISTRATORS}:(OI)(CI)F", f"{us}:(OI)(CI)RX")
        run("icacls", str(where.data), "/grant:r", f"{us}:(OI)(CI)M")

    # -------------------------------------------------------------- the firewall
    def open_firewall(self, exe: Path) -> None:
        """Let other computers reach Box Beacon, on private and work networks. Never on a public one, such as a café's."""
        self.close_firewall()
        run("netsh", "advfirewall", "firewall", "add", "rule", f"name={NAME}", "dir=in", "action=allow", "protocol=TCP",
            "profile=private,domain", f"program={exe}", "enable=yes")

    def close_firewall(self) -> None:
        """Take our rule away, if it's there."""
        run("netsh", "advfirewall", "firewall", "delete", "rule", f"name={NAME}", wrong_is_fine=True)

    # -------------------------------------------------------------- the updates task
    def set_task(self, exe: Path) -> None:
        """Look for updates every 5 minutes, on battery as well, even when nobody's signed in."""
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "task.xml"
            file.write_text(task_xml(exe), encoding="utf-16")
            run("schtasks", "/Create", "/TN", TASK, "/XML", str(file), "/F")

    def remove_task(self) -> None:
        """Stop looking for updates, and end a look that's going on now."""
        run("schtasks", "/End", "/TN", TASK, wrong_is_fine=True)
        run("schtasks", "/Delete", "/TN", TASK, "/F", wrong_is_fine=True)

    # -------------------------------------------------------------- where people look for it
    def list_in_apps(self, where: Places, exe: Path, version: str) -> None:
        """Put Box Beacon in Settings → Apps, with a way to remove it."""
        import winreg

        size = sum(file.stat().st_size for file in exe.parent.rglob("*") if file.is_file()) // 1024
        words = {"DisplayName": NAME, "DisplayVersion": version, "Publisher": MAKER, "DisplayIcon": str(exe), "InstallLocation": str(where.program),
                 "UninstallString": f'"{where.kept_setup}" /remove', "QuietUninstallString": f'"{where.kept_setup}" /remove /quiet',
                 "URLInfoAbout": SITE, "HelpLink": f"{SITE}/support"}
        with winreg.CreateKey(winreg.HKEY_LOCAL_MACHINE, APPS_LIST) as key:
            for name, value in words.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
            for name, value in {"NoModify": 1, "NoRepair": 1, "EstimatedSize": size}.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)

    def remove_from_apps(self) -> None:
        """Take it out of Settings → Apps."""
        import winreg

        try:
            winreg.DeleteKey(winreg.HKEY_LOCAL_MACHINE, APPS_LIST)
        except FileNotFoundError:
            pass

    def add_to_start_menu(self, address: str, icon: Path) -> None:
        """Box Beacon in the Start menu (23), for everybody. It opens the dashboard in the browser."""
        (known_folder(23) / f"{NAME}.url").write_text(f"[InternetShortcut]\nURL={address}\nIconFile={icon}\nIconIndex=0\n", encoding="utf-8")

    def remove_from_start_menu(self) -> None:
        """Take it out of the Start menu."""
        (known_folder(23) / f"{NAME}.url").unlink(missing_ok=True)

    # -------------------------------------------------------------- the network
    def router(self) -> str:
        """The router's address, or ""."""
        return read_router(run("route", "print", "-4", wrong_is_fine=True))

    def dns_servers(self) -> list[str]:
        """The DNS servers this computer uses that are on its own network."""
        return read_dns_servers(run("netsh", "interface", "ipv4", "show", "dnsservers", wrong_is_fine=True))

    def on_public_network(self) -> bool:
        """True if Windows treats every network it's on as a public one, so nobody else can open Box Beacon."""
        said = subprocess.run([str(Path(tool("x")).parent / r"WindowsPowerShell\v1.0\powershell.exe"), "-NoProfile", "-NonInteractive", "-Command",
                               "(Get-NetConnectionProfile).NetworkCategory"], capture_output=True, text=True, errors="replace",
                              creationflags=NO_WINDOW, stdin=subprocess.DEVNULL).stdout.split()
        return bool(said) and set(said) == {"Public"}

    # -------------------------------------------------------------- the end
    def open_page(self, address: str) -> None:
        """Open a page in the person's own browser. Going by way of Explorer means the browser isn't run as an administrator."""
        subprocess.Popen([str(Path(tool("x")).parent.parent / "explorer.exe"), address])

    def delete_later(self, file: Path) -> None:
        """Delete this installer and its folder once it has ended, because Windows won't delete a program that's running.

        It tries for half an hour, in case the window is left open. The folder
        only goes if there's nothing else in it.
        """
        again = f'(for /l %i in (1,1,900) do @if exist "{file}" (del /f /q "{file}" & ping -n 3 127.0.0.1 >nul)) & rd "{file.parent}"'
        subprocess.Popen(f'"{tool("cmd")}" /d /c "{again}"', creationflags=NO_WINDOW, cwd=known_folder(36),  # 36: the Windows folder
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
