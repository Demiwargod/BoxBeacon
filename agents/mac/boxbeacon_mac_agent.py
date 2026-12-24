#!/usr/bin/env python3
"""
Box Beacon agent for Mac.

What it does:
    Once a minute it reads how the Mac is doing (processor, memory, disks and
    their health, battery, network, time since start-up, updates waiting to be
    installed). It sends everything
    to your Box Beacon once, over an encrypted connection, and from then on
    only speaks when something has changed, or every couple of minutes to say
    it's still there. Whatever it doesn't mention is as it was.

    It never reads files, passwords, browsing or anything on the screen. It
    can't be told to do anything, with one exception: fetching a newer version
    of itself, and then only from Box Beacon's official releases. See "keeping
    itself up to date" below.

    Installing (Box Beacon gives you the whole line, in New devices or
    Settings → Agents):
      1. the Mac makes its own private key, which never leaves it;
      2. it swaps the one-time code for a certificate made for that key;
      3. it checks Box Beacon's fingerprint matches the one in the line, so it
         can't be fooled into reporting to something else;
      4. macOS's own scheduler, launchd, runs it once a minute from then on.

    Commands, all run with sudo:
      install     set this Mac up (use the line from Box Beacon)
      report      send one report now
      show        print what would be sent, and send nothing
      uninstall   remove the agent, its key and its certificate

What uses it: launchd, on the Mac. app/hardware.py turns what it sends into the
Mac's page, and app/secure_agents.py gives it its certificate.
What it needs: macOS 11 or later, and Python 3. A Mac without Python 3 offers
to install Apple's developer tools the first time python3 is run; choose
Install, wait for it to finish, then paste the line again. Nothing else is
needed: only programs that come with macOS are used.
"""

from __future__ import annotations

import argparse
import base64
import calendar
import hashlib
import json
import os
import plistlib
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

VERSION = "2.3.1"
FOLDER = Path("/Library/Application Support/BoxBeacon")
JOB = Path("/Library/LaunchDaemons/com.demiwargods.boxbeacon.plist")
JOB_NAME = "com.demiwargods.boxbeacon"
LOG = Path("/Library/Logs/BoxBeacon.log")
UPDATES = Path("/Library/Preferences/com.apple.SoftwareUpdate.plist")  # where macOS notes what its own check for updates found
GB = 1024 ** 3


class AgentProblem(Exception):
    """Something to tell the person, in words that say what to do next. `code` is Box Beacon's answer, if it gave one."""

    def __init__(self, message: str, code: int = 0):
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------------ asking macOS
def run(*command: str, timeout: int = 20) -> str:
    """What a macOS command prints, or "" if it isn't there or didn't work."""
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=timeout, errors="ignore").stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def run_plist(*command: str):
    """The same, for commands that answer in Apple's property list format. None if it can't be read."""
    try:
        return plistlib.loads(subprocess.run(command, capture_output=True, timeout=20).stdout)
    except (OSError, subprocess.SubprocessError, plistlib.InvalidFileException, ValueError):
        return None


def safely(read, otherwise=None):
    """A reading, or `otherwise` if this Mac gives an odd answer: that mustn't lose the rest of the report."""
    try:
        return read()
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, OSError):
        return otherwise


def number(text) -> float | None:
    """The first number in some text, or None."""
    found = re.search(r"-?\d+(?:\.\d+)?", str(text or ""))
    return float(found.group()) if found else None


# ------------------------------------------------------------------ the readings
def cpu_percent(top_output: str) -> float | None:
    """How busy the processor is, from `top`. The last line counts: the first covers all the time since start-up."""
    idle = re.findall(r"CPU usage:.*?([\d.]+)% idle", top_output)
    return round(100 - float(idle[-1]), 1) if idle else None


def memory(vm_stat_output: str, total: float | None) -> dict:
    """Memory in use, worked out the way Activity Monitor does: apps, wired and compressed."""
    page = number(re.search(r"page size of (\d+)", vm_stat_output).group(1)) if "page size of" in vm_stat_output else 16384
    pages = {name.strip().strip('"').lower(): int(count) for name, count in re.findall(r"^(.+?):\s+(\d+)\.$", vm_stat_output, re.M)}
    if not total or "pages wired down" not in pages:
        return {}
    apps = pages.get("anonymous pages", 0) - pages.get("pages purgeable", 0)
    used = (apps + pages["pages wired down"] + pages.get("pages occupied by compressor", 0)) * page
    return {"used_percent": round(min(100, used / total * 100), 1), "total_bytes": int(total)}


def volumes(df_output: str) -> list[dict]:
    """How full the Mac's own disk is, and any plugged-in drives, from `df -k`."""
    out = []
    for line in df_output.splitlines()[1:]:
        found = re.match(r"^(\S+)\s+(\d+)\s+(\d+)\s+(\d+)\s+\d+%\s+(?:\d+\s+\d+\s+\d+%\s+)?(/.*)$", line)
        if not found:
            continue
        device, blocks, _, free, mount = found.groups()
        # macOS splits its own disk in two. The Data half is where everything you add goes.
        name = "Macintosh HD" if mount == "/System/Volumes/Data" else mount[len("/Volumes/"):] if mount.startswith("/Volumes/") else ""
        if not name or not device.startswith("/dev/") or int(blocks) == 0:
            continue
        # Used by anyone sharing the space, not just this volume: that's what fills up.
        out.append({"mount": name[:20], "used_percent": round(100 * (1 - int(free) / int(blocks)), 1), "total_bytes": int(blocks) * 1024})
    return out


def drives() -> list[dict]:
    """The health of each real drive, as macOS sees it."""
    listing = run_plist("diskutil", "list", "-plist", "physical") or {}
    health = {"Verified": "Healthy", "Failing": "Unhealthy"}
    out = []
    for name in listing.get("WholeDisks", [])[:8]:
        info = run_plist("diskutil", "info", "-plist", name) or {}
        status = info.get("SMARTStatus", "")
        if status in health:  # most plugged-in drives don't say
            out.append({"name": str(info.get("MediaName") or name)[:50], "media": "SSD" if info.get("SolidState") else "HDD",
                        "health": health[status]})
    return out


def battery(found) -> dict | None:
    """A MacBook's battery: how much it holds compared with new, its charge, and its cycles."""
    details = found[0] if isinstance(found, list) and found else None
    if not isinstance(details, dict) or not details.get("DesignCapacity"):
        return None
    holds = details.get("AppleRawMaxCapacity") or details.get("NominalChargeCapacity") or details.get("MaxCapacity")
    full, now = details.get("MaxCapacity"), details.get("CurrentCapacity")
    return {"health_percent": round(min(100, holds / details["DesignCapacity"] * 100)) if holds else None,
            "charge_percent": round(min(100, now / full * 100)) if full and now is not None else None,
            "cycles": details.get("CycleCount"), "plugged_in": bool(details.get("ExternalConnected"))}


def network(ports_output: str, counters_output: str) -> list[dict]:
    """The network connections in use, and errors on them since start-up."""
    names = dict((device, name) for name, device in re.findall(r"Hardware Port: (.+)\nDevice: (\S+)", ports_output))
    out = []
    for line in counters_output.splitlines()[1:]:
        parts = line.split()
        # Only the row with the hardware counts, and only connections that have carried something.
        if len(parts) >= 10 and parts[0] in names and parts[2].startswith("<Link") and int(parts[-7]) > 0:
            out.append({"name": names[parts[0]][:40], "errors": int(parts[-6]) + int(parts[-3])})
    return out


def updates_waiting(notes: dict) -> dict:
    """The updates macOS has found but not installed, and when it last looked.

    This only reads what macOS has already noted down. It never looks for, downloads or installs anything.
    """
    found = []
    for update in notes.get("RecommendedUpdates") or []:
        if isinstance(update, dict):
            name, version = str(update.get("Display Name") or update.get("Identifier") or "An update"), str(update.get("Display Version") or "")
            found.append({"name": (name if version in name else f"{name} {version}")[:120], "security": "security" in name.lower()})
    looked = next((notes[k] for k in ("LastSuccessfulDate", "LastFullSuccessfulDate") if notes.get(k)), None)
    return {"by": "macos", "looked": calendar.timegm(looked.utctimetuple()) if looked else None, "count": len(found), "security": sum(u["security"] for u in found), "names": found[:20]}


def address(server: str) -> str | None:
    """This Mac's address on the network, as seen on the way to Box Beacon."""
    host = server.split("://", 1)[-1].split("/", 1)[0].rsplit(":", 1)[0]
    interface = re.search(r"interface: (\S+)", run("route", "-n", "get", host))
    return run("ipconfig", "getifaddr", interface.group(1)) or None if interface else None


def build_report(server: str, folder: Path = FOLDER) -> dict:
    """Everything that's sent, and nothing else is."""
    # The serial number is in here too, which is why only two parts of it are used below.
    hardware = safely(lambda: dict(json.loads(run("system_profiler", "SPHardwareDataType", "-json"))["SPHardwareDataType"][0]), {})
    started = re.search(r"sec = (\d+)", run("sysctl", "-n", "kern.boottime"))
    return {
        "hostname": (run("scutil", "--get", "ComputerName") or os.uname().nodename)[:64],
        "os": f"macOS {run('sw_vers', '-productVersion')}".strip(),
        "model": hardware.get("machine_name") or run("sysctl", "-n", "hw.model") or None,
        "cpu_name": hardware.get("chip_type") or run("sysctl", "-n", "machdep.cpu.brand_string") or None,
        "ip": safely(lambda: address(server)),
        "uptime_s": int(time.time()) - int(started.group(1)) if started else None,
        "agent_version": f"mac {VERSION}",
        "can_update": True,
        "update_problem": update_problem(folder),
        "cpu": {"load_percent": safely(lambda: cpu_percent(run("top", "-l", "2", "-n", "0", "-s", "2")))},
        "memory": safely(lambda: memory(run("vm_stat"), number(run("sysctl", "-n", "hw.memsize"))), {}),
        "volumes": safely(lambda: volumes(run("df", "-k")), []),
        "disks": safely(drives, []),
        "battery": safely(lambda: battery(run_plist("ioreg", "-r", "-c", "AppleSmartBattery", "-a"))),
        "network": safely(lambda: network(run("networksetup", "-listallhardwareports"), run("netstat", "-ibn")), []),
        "updates": safely(lambda: updates_waiting(plistlib.loads(UPDATES.read_bytes()))),
    }


# ------------------------------------------------------------------ saying only what's new
HIGH, A_LOT = 70, 10      # a number this high that has moved this much is worth saying at once
FULL_EVERY = 3600         # everything is sent once an hour anyway, in case something was missed
# These change all the time and never matter much, so they go along with the next message.
CAN_WAIT = {"uptime_s", "charge_percent", "errors", "looked"}


def readings(value, name: str = "") -> dict:
    """Every reading in a report by itself: {"cpu.load_percent": 7, "volumes.0.mount": "Macintosh HD"}."""
    if not isinstance(value, (dict, list)):
        return {name: value}
    inside = value.items() if isinstance(value, dict) else enumerate(value)
    return {path: one for key, part in inside for path, one in readings(part, f"{name}.{key}".strip(".")).items()}


def is_number(value) -> bool:
    """True for a number. Python counts True and False as numbers, and they aren't here."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def worth_saying(before: dict, now: dict) -> bool:
    """True if something has changed that Box Beacon should hear about at once.

    Most numbers wobble all day long, and those can wait for the next sign of
    life, a couple of minutes away at most. One that's high and has moved a lot
    can't wait, and nor can anything that isn't a number: a drive's health, say.
    """
    before, now = readings(before), readings(now)
    for name in {*before, *now}:
        old, new = before.get(name), now.get(name)
        if old == new or name.split(".")[-1] in CAN_WAIT:
            continue
        if is_number(old) and is_number(new):
            if max(old, new) >= HIGH and abs(new - old) >= A_LOT:
                return True
        elif not (is_number(old) and new is None) and not (is_number(new) and old is None):  # a sensor may come and go
            return True
    return False


def recall(folder: Path) -> dict:
    """What Box Beacon already knows: its receipt for the last report, that report, and when it was last spoken to.
    {} if there's nothing usable, and then everything is sent again."""
    try:
        known = json.loads((folder / "known.json").read_text(encoding="utf-8"))
        for name in ("spoke", "full_at", "quiet"):
            known[name] = float(known[name])
        return known if isinstance(known["report"], dict) and known["receipt"] else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def news(known: dict, report: dict, now: float) -> dict | None:
    """What to send now: everything, only what has changed, or None when there's nothing worth saying yet."""
    if not known or not 0 <= now - known["full_at"] < FULL_EVERY:
        return report
    before, silent = known["report"], now - known["spoke"]
    changes = {name: value for name, value in report.items() if value != before.get(name) and name != "uptime_s"}
    # Box Beacon adds up the time since start-up by itself, so that's only news after a restart.
    restarted = is_number(before.get("uptime_s")) and is_number(report["uptime_s"]) and report["uptime_s"] < before["uptime_s"] + silent - 120
    if restarted:
        changes["uptime_s"] = report["uptime_s"]
    # A look takes a few seconds, so "nearly time" counts as time.
    if 0 <= silent < known["quiet"] - 15 and not restarted and not worth_saying(before, report):
        return None
    return {"since": known["receipt"], "changes": changes}


# ------------------------------------------------------------------ keys and certificates
def openssl(*arguments: str) -> bytes:
    """Run the openssl that comes with macOS, or stop with what it said."""
    done = subprocess.run(["/usr/bin/openssl", *arguments], capture_output=True, timeout=60)
    if done.returncode:
        raise AgentProblem(f"This Mac couldn't make its key or certificate: {done.stderr.decode(errors='ignore').strip()[-200:]}")
    return done.stdout


def make_key_and_request(folder: Path, key: str) -> str:
    """Make a private key only root can read, and the request that asks Box Beacon to sign it."""
    openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(folder / key))
    os.chmod(folder / key, 0o600)
    # Box Beacon ignores the name in the request and chooses its own.
    return openssl("req", "-new", "-key", str(folder / key), "-subj", "/CN=mac", "-sha256").decode()


def fingerprint_of(certificate: Path) -> str:
    """The fingerprint people compare: the first 16 bytes of SHA-256 of the raw public key, in groups of 4."""
    text = openssl("x509", "-in", str(certificate), "-noout", "-pubkey").decode()
    der = base64.b64decode("".join(line for line in text.splitlines() if "-----" not in line))
    digest = hashlib.sha256(der[-65:]).hexdigest().upper()[:32]  # the key itself is the last 65 bytes
    return " ".join(digest[i:i + 4] for i in range(0, 32, 4))


def tidy(fingerprint: str) -> str:
    """A fingerprint without its spaces, in capitals, ready to compare."""
    return "".join(fingerprint.split()).upper()


# ------------------------------------------------------------------ talking to Box Beacon
def ask(url: str, body: dict | None = None, context: ssl.SSLContext | None = None, headers: dict | None = None) -> bytes:
    """Send some JSON (or just fetch, with no body) and return the answer, or stop with Box Beacon's own words about what's wrong."""
    request = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", "User-Agent": f"boxbeacon-agent/{VERSION}", **(headers or {})})
    # Never through a proxy: Box Beacon is on this network, and a proxy couldn't pass on the certificate.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context))
    try:
        with opener.open(request, timeout=30) as answer:
            return answer.read()
    except urllib.error.HTTPError as problem:
        try:
            detail = json.loads(problem.read()).get("detail", "")
        except ValueError:
            detail = ""
        raise AgentProblem(detail or f"Box Beacon answered with error {problem.code}.", problem.code) from None
    except (OSError, ValueError) as problem:
        raise AgentProblem(f"Couldn't reach Box Beacon at {url.split('/api')[0].split('/v1')[0]} ({problem}). "
                           "Check this Mac is on the same network, and that the address is right.") from None


def post(url: str, body: dict, context: ssl.SSLContext | None = None) -> dict:
    """Send some JSON and return the JSON that comes back."""
    return json.loads(ask(url, body, context))


def secure_connection(folder: Path) -> ssl.SSLContext:
    """An encrypted connection that trusts only your Box Beacon, and shows it this Mac's certificate.

    The name in Box Beacon's certificate isn't checked, because its address may
    change. What's checked is stronger: it must be signed by the very key whose
    fingerprint was compared at install.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_REQUIRED
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_verify_locations(cafile=str(folder / "box-beacon.pem"))
    context.load_cert_chain(str(folder / "certificate.pem"), str(folder / "key.pem"))
    return context


def report(folder: Path) -> str:
    """Have a look, and tell Box Beacon what's new. Then do the two things it may ask for: swap a certificate
    that has nearly run out for a new one, and fetch a newer version of this agent."""
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    where, found, known, now = f"{config['report_url']}/v1/report", build_report(config["report_url"], folder), recall(folder), time.time()
    message, answer = news(known, found, now), {}
    if message is None:
        return "nothing new"
    connection = secure_connection(folder)
    if message is not found:
        try:
            answer = post(where, message, connection)
        except AgentProblem as problem:
            if problem.code != 409:  # 409: it doesn't have the report these changes belong to
                raise
    if not answer.get("receipt"):  # an older Box Beacon doesn't give one: it wants everything, every time
        answer, known = post(where, found, connection), {"full_at": now}
    private_file(folder / "known.json", json.dumps({"report": found, "receipt": str(answer.get("receipt") or ""), "spoke": now,
                                                    "full_at": known["full_at"], "quiet": min(3600, int(answer.get("quiet_s") or 0))}))
    if answer.get("renew"):
        request = make_key_and_request(folder, "new-key.pem")
        renewed = post(f"{config['report_url']}/v1/renew", {"csr": request}, secure_connection(folder))
        (folder / "new-certificate.pem").write_text(renewed["certificate"], encoding="utf-8")
        # Both files are ready before either is swapped, so a power cut can't leave a key without its certificate for long.
        (folder / "new-key.pem").replace(folder / "key.pem")
        (folder / "new-certificate.pem").replace(folder / "certificate.pem")
        print("The certificate has been renewed.")
    if wanted(folder, answer.get("update")):
        install_update(folder, answer["update"])
    return str(answer.get("status", "?"))


def private_file(path: Path, text: str) -> None:
    """Write a file only root can read, all in one go, so a power cut can't leave half of one."""
    working = path.with_name(path.name + ".new")
    working.touch(mode=0o600)
    working.write_text(text, encoding="utf-8")
    working.replace(path)


# ------------------------------------------------------------------ keeping itself up to date
# Box Beacon's answer can say that a newer version is out. All it gives is the
# version's number and the fingerprint the file must have. The file comes from
# the official releases, at the address here, so not even someone who had taken
# over your Box Beacon could make this Mac run a program of their own.
OFFICIAL = "https://raw.githubusercontent.com/Demiwargod/BoxBeacon/refs/tags"
TRY_AGAIN_AFTER = 86400


def parts_of(version) -> tuple[int, ...]:
    """"2.0.10" as (2, 0, 10), so versions compare as numbers. () if it isn't a version."""
    return tuple(int(part) for part in version.split(".")) if re.fullmatch(r"\d{1,4}(\.\d{1,4}){2}", str(version)) else ()


def update_problem(folder: Path) -> dict | None:
    """What went wrong with the last new version, for a day. After that it may be tried again."""
    try:
        problem = json.loads((folder / "update-problem.json").read_text(encoding="utf-8"))
        fresh = 0 <= time.time() - problem["at"] < TRY_AGAIN_AFTER and parts_of(problem["version"]) > parts_of(VERSION)
        return {name: str(problem[name])[:300] for name in ("version", "step", "why")} if fresh else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def wanted(folder: Path, update) -> bool:
    """True if what Box Beacon offers makes sense, is newer than this, and hasn't just failed here."""
    if not isinstance(update, dict) or not parts_of(update.get("release")) or not re.fullmatch(r"[0-9a-f]{64}", str(update.get("sha256"))):
        return False
    failed = (update_problem(folder) or {}).get("version") == update.get("version")
    return parts_of(update.get("version")) > parts_of(VERSION) and (update.get("again") is True or not failed)


def fetch(release: str) -> bytes:
    """This program, as it is in an official release. curl does it, because it always knows which websites a Mac trusts."""
    for letter in "vV":  # releases have been named both ways
        done = subprocess.run(["/usr/bin/curl", "-fsS", "--proto", "=https", "--max-time", "30", "--max-filesize", "2000000",
                               f"{OFFICIAL}/{letter}{release}/agents/mac/boxbeacon_mac_agent.py"], capture_output=True, timeout=40)
        if done.returncode == 0:
            return done.stdout
        if done.returncode != 22:  # 22: there's nothing at that address
            raise AgentProblem(done.stderr.decode(errors="ignore").strip()[-150:] or "no answer")
    raise AgentProblem(f"release {release} isn't there")


def try_out(program: Path) -> str:
    """Let a new version send a report. Returns "" if that worked, or why it didn't."""
    why = ""
    for _ in range(2):  # twice, in case the network hiccups at just the wrong moment
        try:
            tried = subprocess.run([sys.executable, str(program), "report"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
            if tried.returncode == 0:
                return ""
            why = (tried.stdout.strip().splitlines() or ["it didn't say why"])[-1][:200]
        except subprocess.TimeoutExpired:
            why = "it never finished"
        time.sleep(3)
    return why


def install_update(folder: Path, update: dict) -> None:
    """Fetch a newer version, check it, try it, and only then put it in place of this one."""
    new, step, version = folder / "new-version.py", "fetch", update["version"]
    try:
        try:
            data = fetch(update["release"])
        except (AgentProblem, OSError, subprocess.SubprocessError) as problem:
            raise AgentProblem(f"Couldn't fetch {version} from GitHub ({problem}). Check this Mac can reach raw.githubusercontent.com.") from None
        step = "check"
        if hashlib.sha256(data).hexdigest() != update["sha256"] or f'\nVERSION = "{version}"\n'.encode() not in data:
            raise AgentProblem("The file on GitHub isn't the one Box Beacon expects, so it wasn't used.")
        step = "try"
        new.write_bytes(data)
        why = try_out(new)
        if why:
            raise AgentProblem(f"{version} was tried and didn't work here ({why}), so the old version was kept.")
        new.replace(folder / "agent.py")
        (folder / "update-problem.json").unlink(missing_ok=True)
        print(f"{time.strftime('%d %b %H:%M')}  Updated from {VERSION} to {version}.")
    except (AgentProblem, OSError) as problem:
        new.unlink(missing_ok=True)
        private_file(folder / "update-problem.json", json.dumps({"version": version, "step": step, "why": str(problem), "at": time.time()}))
        print(f"{time.strftime('%d %b %H:%M')}  Not updated: {problem}")


# ------------------------------------------------------------------ installing and removing
def job(folder: Path) -> dict:
    """The launchd job: run a report every minute, as root, starting when the Mac does."""
    # Apple's own python3 stays at this address when it's updated; fall back to whichever one is running this.
    python = "/usr/bin/python3" if run("xcode-select", "-p") else sys.executable
    return {"Label": JOB_NAME, "ProgramArguments": [python, str(folder / "agent.py"), "report"],
            "RunAtLoad": True, "StartInterval": 60, "ProcessType": "Background", "LowPriorityIO": True,
            "StandardOutPath": str(LOG), "StandardErrorPath": str(LOG)}


def install(server: str, code: str, fingerprint: str, program: str = "", folder: Path = FOLDER) -> None:
    """Set this Mac up. Nothing is kept unless every step works.

    `fingerprint` is Box Beacon's own and `program` is this program's, as SHA-256. Both come from the pasted line.
    """
    server = server.rstrip("/")
    if len(tidy(fingerprint)) != 32:
        raise AgentProblem("Paste the whole line from Box Beacon: it holds the address, the code and the fingerprint.")
    working = folder.with_name(folder.name + ".new")
    shutil.rmtree(working, ignore_errors=True)
    working.mkdir(parents=True, mode=0o700)
    try:
        print("1 of 4  Making this Mac's own key")
        # The line runs this program straight from the network, so fetch a copy to keep before the code is used up.
        # It's kept as agent.py: what the job below runs, and what a newer version takes the place of.
        copy = ask(f"{server}/api/enrol/mac", headers={"X-Enrol-Code": code})
        if program and hashlib.sha256(copy).hexdigest() != program.lower():
            raise AgentProblem("The program that arrived isn't the one your Box Beacon made, so nothing was installed. "
                               "Make a new line in Box Beacon and try again.")
        (working / "agent.py").write_bytes(copy)
        request = make_key_and_request(working, "key.pem")
        print("2 of 4  Joining Box Beacon with the one-time code")
        joined = post(f"{server}/api/enrol", {"code": code, "csr": request, "hostname": run("scutil", "--get", "ComputerName")})
        (working / "certificate.pem").write_text(joined["certificate"], encoding="utf-8")
        (working / "box-beacon.pem").write_text(joined["ca_certificate"], encoding="utf-8")
        print("3 of 4  Checking it really is your Box Beacon")
        if tidy(fingerprint_of(working / "box-beacon.pem")) != tidy(fingerprint):
            raise AgentProblem("The fingerprints don't match, so this isn't your Box Beacon. Nothing was installed. "
                               "Check the address in the line, and remove this Mac in Settings → Agents.")
        (working / "config.json").write_text(json.dumps({"report_url": joined["report_url"]}), encoding="utf-8")
        status = report(working)
        shutil.rmtree(folder, ignore_errors=True)
        working.replace(folder)
    except BaseException:
        shutil.rmtree(working, ignore_errors=True)
        raise
    print("4 of 4  Starting it, now and whenever this Mac starts")
    stop()
    JOB.write_bytes(plistlib.dumps(job(folder)))
    os.chmod(JOB, 0o644)
    subprocess.run(["launchctl", "bootstrap", "system", str(JOB)], check=False)
    print(f"Done. {joined['name']} is on the dashboard now. Its first report said: {status}.")


def stop() -> None:
    """Stop the job if it's there."""
    subprocess.run(["launchctl", "bootout", f"system/{JOB_NAME}"], capture_output=True, check=False)


def uninstall(folder: Path = FOLDER) -> None:
    """Remove everything install() added."""
    stop()
    JOB.unlink(missing_ok=True)
    shutil.rmtree(folder, ignore_errors=True)
    LOG.unlink(missing_ok=True)
    print("The Box Beacon agent has been removed. Remove this Mac in Settings → Agents too.")


def main() -> int:
    """Work out what was asked for and do it. Returns 1 if it didn't work."""
    parser = argparse.ArgumentParser(description="Box Beacon agent for Mac")
    parser.add_argument("what", choices=["install", "report", "show", "uninstall"])
    parser.add_argument("--server", default="")
    parser.add_argument("--code", default="")
    parser.add_argument("--fingerprint", default="")
    parser.add_argument("--program", default="")
    given = parser.parse_args()
    if given.what == "show":
        print(json.dumps(build_report(given.server or "http://192.168.1.1"), indent=2))
        return 0
    if os.geteuid() != 0:
        print("Put sudo in front of the line, and type this Mac's password when it asks.")
        return 1
    try:
        if given.what == "install":
            install(given.server, given.code, given.fingerprint, given.program)
        elif given.what == "uninstall":
            uninstall()
        else:
            # Start the log again once it's big. It only ever holds one short line for each problem.
            if LOG.exists() and LOG.stat().st_size > 1024 * 1024:
                LOG.write_text("")
            report(FOLDER)
    except AgentProblem as problem:
        print(f"{time.strftime('%d %b %H:%M')}  {problem}")
        return 1
    except FileNotFoundError:
        print("The agent isn't installed on this Mac. Use the line from Box Beacon to install it.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
