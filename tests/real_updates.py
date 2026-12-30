"""
Test 1 on a real Windows PC and a real Linux machine: the update helper, from saying yes to taking it back.

GitHub runs this on Windows and Ubuntu (.github/workflows/real-machines.yml).
It installs an update on the machine it runs on, so don't run it on your own.

What it does:
    Starts a Box Beacon on this machine, puts the agent on it, and allows it to
    be updated with the very line a person would paste. Then it checks that:
      1. the helper says yes, the machine stops updating itself, and nobody
         but an administrator can change the helper's folder;
      2. the updates this machine is really missing are on the patch report,
         each with a date;
      3. on Windows, somebody who's signed in is asked first: the question
         comes up on the screen, says the right thing, and Start now works;
      4. one small update goes in for real, and passes all three checks;
      5. a newer version of the helper is fetched, checked and put in place;
      6. taking it back leaves nothing behind, and the machine looks after
         its own updates again.

    These machines can't be restarted: GitHub would take that for a crash. So
    the copy of the helper under test has that one command changed. A restart
    has to be tried on a machine of your own.

What it needs: what tests/real_machine.py needs, whose pieces it uses.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests import real_machine as machine  # noqa: E402 - found once the line above has run
from tests.real_machine import SYSTEM, check, paste, run, say, until  # noqa: E402

HELPER = {"windows": "agents/updates/boxbeacon-updates.ps1", "linux": "agents/updates/boxbeacon_updates.py"}[SYSTEM]
FOLDER = Path("C:/Program Files/Box Beacon Update Helper") if SYSTEM == "windows" else Path("/opt/boxbeacon-updates")
# A virus list is the one update there always is on GitHub's Windows machine. It's left out for people, because it looks after itself, so the copy under test has that changed too.
VIRUS_LISTS = [(b"$LeaveOut = 'e0789628-ce08-4437-be74-2495b842f43b', ", b"$LeaveOut = "), (b"    if ($Now - [long]$State.virus_at -lt 43200) { return }", b"    return")]
RESTART = {"windows": (b"    & shutdown.exe /r /t 60 /d p:2:17", b"    & cmd.exe /c echo /d p:2:17"), "linux": (b'["systemctl", "reboot"]', b'["true"]')}[SYSTEM]
PICTURES = Path("pictures")


def powershell(script: str, wrong_is_fine: bool = False) -> str:
    """Run a few lines in Windows' own PowerShell."""
    return run("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script, wrong_is_fine=wrong_is_fine)


class Site(machine.Site):
    """The same Box Beacon, with the helper in place of the agent as the program that's swapped and served."""

    def comes_with(self, program: bytes) -> None:
        """Start again as a Box Beacon that comes with this helper."""
        self.stop()
        (self.folder / HELPER).write_bytes(program)
        self.start()

    def plan(self) -> dict:
        """Everything the Update controller's pages show."""
        return self.ask("GET", "/api/updates-plan")

    def me(self) -> dict:
        """This machine, on the patch report."""
        return next((m for m in self.plan()["report"]), {})


def make_site() -> Site:
    """A copy of the code, pointed at the pretend GitHub, whose helper never restarts this machine."""
    machine.AGENT = HELPER    # so that's what the pretend GitHub has
    site = Site()
    machine.SITE = site
    check("the helper restarts in one place", site.this_one.count(RESTART[0]) == 1)
    site.this_one = site.this_one.replace(*RESTART)
    for before, after in VIRUS_LISTS if SYSTEM == "windows" else ():
        check("and leaves virus lists alone in one place", site.this_one.count(before) == 1, before)
        site.this_one = site.this_one.replace(before, after)
    (site.folder / HELPER).write_bytes(site.this_one)
    machine.play_github(site)
    return site


def kept(name: str) -> str:
    """One of the helper's files, or what the system says about it not being there. On Linux only root can look in its folder."""
    return run("cmd", "/c", "type", str(FOLDER / name), wrong_is_fine=True) if SYSTEM == "windows" else run("sudo", "cat", str(FOLDER / name), wrong_is_fine=True)


def show_logs() -> None:
    """Everything the helper wrote down, for when something has gone wrong."""
    for name in ("agent.log", "state.json", "applied.json", "apply.log", "question.json", "update-problem.json"):
        print(f"--- {name}\n{kept(name)[-3000:]}")
    if SYSTEM == "windows":
        print(powershell("Get-ScheduledTask 'Box Beacon Update Helper*' | ForEach-Object { $i = $_ | Get-ScheduledTaskInfo; \"$($_.TaskName): $($_.State), last $($i.LastTaskResult) at $($i.LastRunTime)\" }", wrong_is_fine=True))
    else:
        print(run("sudo", "journalctl", "-u", "boxbeacon-updates", "-u", "boxbeacon-apply", "--no-pager", "-n", "60", wrong_is_fine=True))
    print(machine.SITE.data.with_name("server.log").read_text(errors="replace")[-3000:])


# ------------------------------------------------------------------ what differs between the two
def own_updates_are_off() -> bool:
    """Whether the machine has stopped updating itself."""
    if SYSTEM == "windows":
        return powershell("(Get-ItemProperty 'HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate\\AU' -ErrorAction SilentlyContinue).NoAutoUpdate", wrong_is_fine=True).strip() == "1"
    return Path("/etc/apt/apt.conf.d/99boxbeacon-updates").exists()


def ready_this_machine() -> None:
    """GitHub switches these machines' own updates off. Switch on what a normal one has."""
    if SYSTEM == "windows":
        subprocess.Popen(["explorer.exe"])    # the desktop of somebody who's signed in, which GitHub's machine starts without
        say(powershell("Set-Service wuauserv -StartupType Manual; Remove-ItemProperty 'HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate\\AU' -Name NoAutoUpdate -ErrorAction SilentlyContinue; "
                       "Get-ChildItem 'HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate' -Recurse -ErrorAction SilentlyContinue | Out-String; (Get-ItemProperty 'HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate' -ErrorAction SilentlyContinue | Out-String); "
                       "\"Update rules from a company: $(Test-Path HKLM:\\SOFTWARE\\Microsoft\\PolicyManager\\current\\device\\Update)\"; Get-Process explorer -ErrorAction SilentlyContinue | Select-Object Id, SessionId | Out-String; (Get-Process -Id $PID).SessionId", wrong_is_fine=True).strip())


def left_behind() -> str:
    """Anything of the helper's that's still on this machine."""
    if SYSTEM == "windows":
        tasks = powershell("(Get-ScheduledTask 'Box Beacon Update Helper*' -ErrorAction SilentlyContinue | Measure-Object).Count").strip()
        keys = powershell("(Get-ChildItem Cert:\\LocalMachine\\My, Cert:\\LocalMachine\\REQUEST | Where-Object { $_.Subject -like 'CN=up-*' -or $_.Subject -eq 'CN=Box Beacon updates' } | Measure-Object).Count").strip()
        return " ".join(filter(None, [f"{tasks} tasks" if tasks != "0" else "", f"{keys} certificates" if keys != "0" else "", "its folder" if FOLDER.exists() else "", "the rule for Windows" if own_updates_are_off() else ""]))
    return " ".join(filter(None, ["the service" if Path("/etc/systemd/system/boxbeacon-updates.service").exists() else "", "its folder" if FOLDER.exists() else "", "the rule for apt" if own_updates_are_off() else ""]))


def only_admins_can_change_it() -> str:
    """Who, apart from administrators and Windows itself, can change something in the helper's folder. It runs as the system, so it has to be nobody."""
    if SYSTEM == "windows":
        return powershell("$fine = 'S-1-5-18', 'S-1-5-32-544', 'S-1-3-0', 'S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464'; Get-ChildItem 'C:\\Program Files\\Box Beacon Update Helper' -Recurse | ForEach-Object { $_.FullName } | "
                          "ForEach-Object { $path = $_; (Get-Acl $path).Access | Where-Object { $_.AccessControlType -eq 'Allow' -and \"$($_.FileSystemRights)\" -match 'Write|Modify|FullControl|Delete|ChangePermissions|TakeOwnership|Create' } | "
                          "ForEach-Object { $sid = $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value; if ($fine -notcontains $sid) { \"$path $($_.IdentityReference) $($_.FileSystemRights)\" } } }").strip()
    return run("sudo", "find", str(FOLDER), "(", "!", "-user", "root", "-o", "-perm", "/022", ")", "-ls").strip()


def press(button: str) -> str:
    """Press a button on the question, the way somebody at the PC would. Gives back what the question said, or "" if it isn't on the screen."""
    said = powershell(f"""Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$name = [Windows.Automation.AutomationElement]::NameProperty
$window = [Windows.Automation.AutomationElement]::RootElement.FindFirst('Children', (New-Object Windows.Automation.PropertyCondition $name, 'Box Beacon'))
if (-not $window) {{ 'not there'; exit }}
$window.FindAll('Descendants', [Windows.Automation.Condition]::TrueCondition) | ForEach-Object {{ "$($_.Current.Name)  [$($_.Current.BoundingRectangle)]" }}
$button = $window.FindFirst('Descendants', (New-Object Windows.Automation.PropertyCondition $name, '{button}'))
if ($button) {{ $button.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke(); 'pressed' }}""", wrong_is_fine=True)
    return said if "pressed" in said else ""


def picture(name: str) -> None:
    """Keep a picture of the screen, for somebody to look at."""
    PICTURES.mkdir(exist_ok=True)
    powershell(f"""Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$all = [Windows.Forms.SystemInformation]::VirtualScreen
$map = New-Object Drawing.Bitmap $all.Width, $all.Height
[Drawing.Graphics]::FromImage($map).CopyFromScreen($all.Location, [Drawing.Point]::Empty, $all.Size)
$map.Save('{(PICTURES / name).resolve()}.png')""", wrong_is_fine=True)


# ------------------------------------------------------------------ the test itself
def say_yes(site: Site) -> None:
    """Put the agent on, then the helper, with the lines a person would paste."""
    say(paste(machine.add_this_machine(site)).strip().splitlines()[-1])
    me = until("this machine can be allowed", site.me, 90)
    check("it isn't yet", not me["allowed"] and me["state"] == "not allowed", me)
    made = site.ask("POST", f"/api/updates-plan/machines/{me['id']}/allow")
    (site.folder / HELPER).write_bytes(site.this_one + b"\n# changed on the way\n")
    said = paste(made["line"], wrong_is_fine=True)
    check("a helper that was changed on the way is refused", "isnottheprogramyourBoxBeaconmade" in "".join(said.split()) and not left_behind(), said + left_behind())
    (site.folder / HELPER).write_bytes(site.this_one)
    say(paste(made["line"]).strip())
    check("the machine doesn't update itself any more", own_updates_are_off())
    check("only administrators can change anything of the helper's", not only_admins_can_change_it(), only_admins_can_change_it())
    until("it has said yes, and what it's missing", lambda: (m := site.me())["allowed"] and m["state"] not in ("quiet", "not allowed") and m, 900)


def everything_now(site: Site) -> None:
    """Set the plan so that something sent early goes now, at any time of day. The usual turn is on another day, or everything would go."""
    now = datetime.now(timezone.utc)
    window = {"week": 3, "day": (now.weekday() + 3) % 7, "from": f"{now - timedelta(hours=1):%H:%M}", "until": f"{now + timedelta(hours=4):%H:%M}"}
    site.ask("PUT", "/api/updates-plan", {"groups": {name: window for name in ("bronze", "silver", "gold", "platinum")}, "places": {"main": {"name": "Here", "days": [], "open": "08:00", "shut": "18:00", "zone": "Etc/UTC"}}})


def pick_one(me: dict) -> str:
    """A small update that doesn't need a restart, from the ones this machine is really missing."""
    names = [name for line in me["missing"] for name in ([line["name"]] if not line.get("others") else line["names"])]
    say(f"Missing: {names}")
    small = (r"Malicious Software Removal", r"Security Intelligence|Defender", r"\.NET", r"") if SYSTEM == "windows" else (r"^(tzdata|curl|jq|nano|vim-tiny|less|rsync|file|sed|tar)$", r"^(?!linux-|systemd|libc|dbus|snapd|openssl|libssl|docker|containerd)[a-z0-9.+-]+$")
    return next((n for pattern in small for n in names if re.search(pattern, n)), "")


def one_goes_in(site: Site) -> None:
    """Send one update early, and see it go in for real."""
    me = site.me()
    check("everything it's missing has a date, or a reason why not", all(line["goes"] or line["held"] for line in me["missing"]), me["missing"])
    name = pick_one(me)
    if not name:
        say("This machine isn't missing anything today, so there's nothing to put in.")
        return
    say(f"Sending {name} early")
    everything_now(site)
    site.ask("POST", "/api/updates-plan/early", {"name": name, "early": True})
    if SYSTEM == "windows":
        check("somebody's signed in", powershell("(Get-Process explorer -ErrorAction SilentlyContinue | Measure-Object).Count").strip() != "0")
        if until("it starts, or somebody is asked first", lambda: site.plan()["asking"] or site.plan()["results"], 300) and site.plan()["asking"]:
            time.sleep(8)
            picture("question")
            say(until("the question is on the screen, and Start now can be pressed", lambda: press("Start now"), 120))
    done = until("its turn is over", lambda: next((r for r in site.plan()["results"] if r["status"] != "going"), None), 2400)
    say(json.dumps({"status": done["status"], "checks": {k: [c["ok"], c["why"]] for k, c in done["checks"].items()}, "updates": [u["name"] for u in done["updates"]], "reason": done.get("reason")}, indent=1))
    say(json.dumps(done["log"][:12], indent=1))
    say(json.dumps(done["checks"]["in"]["rows"], indent=1))
    show_logs()
    check("only the one that was sent went in", [u["name"] for u in done["updates"]] == [name] and len(done["checks"]["in"]["rows"]) == 1, done)
    check("it went in", done["checks"]["in"]["ok"], done["checks"]["in"])
    if done["checks"]["in"]["rows"][0]["after"] == "Not offered any more":
        say("It had gone in some other way by the time its turn came, and it says so. So nothing was installed today.")
    if done["checks"]["back"]["ok"]:
        check("and it passed", done["status"] == "passed" and not site.plan()["block"], done)
    else:
        say("It wanted a restart, and these machines can't have one. So it was right to say that it didn't come back.")
        check("everything stopped, and it says why", site.plan()["block"] and "restart" in done["checks"]["back"]["why"], done)
        site.ask("POST", "/api/updates-plan/accept", {"why": "It can't restart here"})


def a_newer_helper(site: Site) -> None:
    """The helper keeps itself up to date."""
    site.comes_with(site.newer("9.0.1"))
    until("the helper is on 9.0.1, all by itself", lambda: "9.0.1" in kept("boxbeacon-updates.ps1" if SYSTEM == "windows" else "updates.py"), 400)


def take_it_back(site: Site) -> None:
    """Press Take it back, and see the machine tidy up after itself."""
    site.ask("DELETE", f"/api/updates-plan/machines/{site.me()['id']}/allow")
    until("nothing of the helper is left, and the machine looks after its own updates", lambda: not left_behind(), 240)


def main() -> None:
    """Everything in the list at the top, in that order."""
    machine.show_logs = show_logs
    ready_this_machine()
    site = make_site()
    machine.Counter(machine.SEEN_WEB, machine.WEB), machine.Counter(machine.SEEN_AGENTS, machine.AGENTS)
    site.start()
    site.ask("POST", "/api/agents/setup")
    site.ask("PUT", "/api/agents/address", {"address": f"127.0.0.1:{machine.SEEN_WEB}"})
    for words, step in (("1. Saying yes", say_yes), ("2 to 4. One goes in", one_goes_in), ("5. A newer helper", a_newer_helper), ("6. Taking it back", take_it_back)):
        say(f"---- {words}")
        step(site)
    machine.take_it_off()
    site.stop()
    shutil.rmtree(site.folder.parent, ignore_errors=True)
    say("Everything passed.")


if __name__ == "__main__":
    main()
