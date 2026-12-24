#!/usr/bin/env python3
"""
Box Beacon agent for Raspberry Pi and Linux (also works on macOS and Windows).

What it does:
    Once a minute it reads the processor, memory, temperature, disk space and a
    few health checks, and four times a day which updates are waiting to be
    installed. If the machine runs Docker, it also lists its containers: their
    names, images, health, addresses and ports, never their settings or what's
    inside them. It sends everything to your Box Beacon once, and from
    then on only speaks when something has changed, or every couple of minutes
    to say it's still there. Whatever it doesn't mention is as it was.

    It can't be told to do anything, with one exception: fetching a newer
    version of itself, and then only from Box Beacon's official releases. See
    "keeping itself up to date" below.

What uses it: systemd, on a machine set up by app/pi_installer.py or
install.sh, or Docker (docker-compose.yml). app/agents.py turns what it sends
into the machine's page.
What it needs: Python 3.7 or later, and psutil.

Settings come from environment variables (or the matching --options):

    BOXBEACON_URL        http://192.168.1.50:8080        (required)
    BOXBEACON_TOKEN      the AGENT_TOKEN from the server (required)
    BOXBEACON_ID         unique id, default = hostname
    BOXBEACON_NAME       display name, default = hostname
    BOXBEACON_TYPE       pi | linux | windows | qnap      (auto-detected)
    BOXBEACON_INTERVAL   seconds between looks, default 60
    BOXBEACON_DISKS      extra mount points to watch, comma separated
    BOXBEACON_INSECURE   1 = don't verify HTTPS certificate

Running inside Docker? Mount the host in read-only and tell the agent where:
    HOST_PROC=/host/proc  HOST_SYS=/host/sys  HOST_ROOT=/host/root
"""

from __future__ import annotations

import argparse
import calendar
import glob
import hashlib
import http.client
import json
import os
import platform
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import psutil

VERSION = "2.3.0"

HOST_PROC = os.environ.get("HOST_PROC", "")
HOST_SYS = os.environ.get("HOST_SYS", "/sys")
HOST_ROOT = os.environ.get("HOST_ROOT", "")
IN_CONTAINER = bool(HOST_PROC)
if HOST_PROC:
    psutil.PROCFS_PATH = HOST_PROC  # read the host's numbers, not the container's

REAL_FILESYSTEMS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "f2fs", "ntfs", "vfat", "exfat", "apfs", "hfs"}


# ----------------------------------------------------------------------------- helpers
def read_file(path: str) -> str | None:
    """What's in a file, or None if it can't be read."""
    try:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            return fh.read().strip().strip("\x00")
    except OSError:
        return None


def host_path(path: str) -> str:
    """Where one of the machine's own files is, as seen from inside Docker."""
    return f"{HOST_ROOT}{path}" if HOST_ROOT else path


def hostname() -> str:
    """The machine's name."""
    if HOST_ROOT:
        name = read_file(host_path("/etc/hostname"))
        if name:
            return name
    return socket.gethostname().split(".")[0]


def os_name() -> str:
    """The system it runs, e.g. "Debian GNU/Linux 12 (bookworm)"."""
    release = read_file(host_path("/etc/os-release")) or ""
    for line in release.splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip('"')
    return f"{platform.system()} {platform.release()}"


def pi_model() -> str | None:
    """Which Raspberry Pi this is, or None if it isn't one."""
    return read_file(f"{HOST_SYS}/firmware/devicetree/base/model")


def local_ip(server_url: str) -> str | None:
    """Ask the OS which address it would use to reach the server (sends nothing)."""
    try:
        host = server_url.split("://", 1)[-1].split("/", 1)[0].split(":")[0]
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((host, 9))
            return s.getsockname()[0]
    except OSError:
        return None


def temperature() -> float | None:
    """The processor's temperature, or the hottest there is."""
    raw = read_file(f"{HOST_SYS}/class/thermal/thermal_zone0/temp")
    if raw and raw.lstrip("-").isdigit():
        return int(raw) / 1000
    try:
        temps = psutil.sensors_temperatures()  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        return None
    readings = [t.current for group in temps.values() for t in group if t.current]
    return max(readings) if readings else None


# ----------------------------------------------------------------------------- checks
def disks() -> list[dict]:
    """How full each disk is."""
    extra = [d.strip() for d in os.environ.get("BOXBEACON_DISKS", "").split(",") if d.strip()]
    mounts: list[str] = []
    if IN_CONTAINER:
        mounts = ["/", *extra]
    else:
        real = [part for part in psutil.disk_partitions(all=False)
                if part.fstype.lower() in REAL_FILESYSTEMS and not part.mountpoint.startswith(("/boot", "/snap", "/var/lib/docker"))]
        # The same disk can be there several times: systemd gives this service a /tmp of its own, for one.
        # Keep the shortest name of each, which for the main disk is "/".
        once = {part.device: part.mountpoint for part in sorted(real, key=lambda part: -len(part.mountpoint))}
        mounts = sorted(once.values(), key=len) + [m for m in extra if m not in once.values()]

    out = []
    for mount in dict.fromkeys(mounts):
        try:
            usage = psutil.disk_usage(host_path(mount) if IN_CONTAINER else mount)
        except OSError:
            continue
        out.append({"mount": mount, "percent": usage.percent, "total_bytes": usage.total})
    return out


def pi_throttling() -> list[dict]:
    """Raspberry Pi power/heat warnings (the same bits `vcgencmd get_throttled` shows)."""
    raw = None
    for path in glob.glob(f"{HOST_SYS}/devices/platform/*/*firmware*/get_throttled") + glob.glob(
        f"{HOST_SYS}/devices/platform/*firmware*/get_throttled"
    ):
        raw = read_file(path)
        if raw:
            break
    if raw is None and shutil.which("vcgencmd"):
        try:
            raw = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=5).stdout
            raw = raw.strip().split("=")[-1]
        except (OSError, subprocess.SubprocessError):
            raw = None
    if not raw:
        return []
    try:
        value = int(raw, 16)
    except ValueError:
        return []

    issues = []
    if value & 0x1:
        issues.append({"name": "Power", "level": "crit", "detail": "Under-voltage right now - check the power supply"})
    elif value & 0x10000:
        issues.append({"name": "Power", "level": "warn", "detail": "Under-voltage has happened since boot"})
    else:
        issues.append({"name": "Power", "level": "ok", "detail": "No under-voltage"})
    if value & 0x4:
        issues.append({"name": "Throttling", "level": "warn", "detail": "CPU is being throttled now"})
    elif value & 0x8:
        issues.append({"name": "Throttling", "level": "warn", "detail": "Soft temperature limit active"})
    return issues


def reboot_required() -> list[dict]:
    """Whether updates are waiting for a restart."""
    for path in ("/run/reboot-required", "/var/run/reboot-required"):
        if os.path.exists(host_path(path)):
            return [{"name": "Reboot", "level": "warn", "detail": "Updates installed - reboot required"}]
    return []


UPDATES_EVERY = 6 * 3600   # it changes slowly, and working it out takes a small machine a few seconds
MOST_NAMED = 30            # updates sent by name; the rest are only counted
last_updates = {"at": None, "found": None, "changed": []}


def apt_updates(output: str) -> list[dict]:
    """Each update in apt's list: "openssl/stable-security 3.0.15-1 arm64 [upgradable from: 3.0.14-1]". Security ones first."""
    found = [{"name": m[1], "security": "security" in m[2], "new": m[3], "now": m[4]}
             for m in (re.match(r"([^/\s]+)/(\S+) (\S+) \S+ \[upgradable from: ([^\]]+)\]", line) for line in output.splitlines()) if m]
    return sorted(found, key=lambda u: (not u["security"], u["name"]))


def ask_apt(lists: Path) -> list[dict] | None:
    """What apt says could be updated, or None if it can't be asked."""
    ways = [["apt"]]
    if HOST_ROOT:
        # In Docker, it's the machine underneath that matters. Its own apt knows best how to read its own lists.
        # If that can't be started from in here, the container's apt can read them, unless they're of a kind
        # it doesn't know, such as Ubuntu's for newer processors: it would leave those out without a word.
        ways = [["chroot", HOST_ROOT, "apt"]]
        if not any(re.search(r"_binary-[a-z0-9]+v\d+_", p.name) for p in lists.iterdir()):
            ways.append(["apt", "-o", f"Dir={HOST_ROOT}"])
    for way in ways:
        try:
            # Without the two notes apt would like to keep for next time: the disk is read-only from inside Docker.
            done = subprocess.run([*way, "-o", "Dir::Cache::pkgcache=", "-o", "Dir::Cache::srcpkgcache=", "list", "--upgradable"],
                                  capture_output=True, text=True, timeout=120, env={**os.environ, "LC_ALL": "C"})
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode == 0:
            return apt_updates(done.stdout)
    return None


def updates_waiting() -> dict | None:
    """The updates this machine could install, and when it last looked for any. None if it doesn't use apt.

    This only reads the lists the machine already has. It never downloads or installs anything.
    """
    lists, installed = Path(host_path("/var/lib/apt/lists")), Path(host_path("/var/lib/dpkg/status"))
    if not lists.is_dir() or not shutil.which("apt"):
        return None
    # Asking takes a second or two, so it's done four times a day, and whenever somebody has updated something.
    changed = [p.stat().st_mtime for p in (lists, installed) if p.exists()]
    if last_updates["at"] is None or time.monotonic() - last_updates["at"] >= UPDATES_EVERY or changed != last_updates["changed"]:
        last_updates.update(at=time.monotonic(), changed=changed, found=ask_apt(lists))
    found = last_updates["found"]
    if found is None:
        return None
    # With no lists there, it has never looked (or they've been cleared out), and nothing waiting would mean nothing.
    held = any(p.is_file() and p.name != "lock" for p in lists.iterdir())
    looked = int(max(p.stat().st_mtime for p in (lists, lists / "partial") if p.exists())) if held else None
    return {"by": "apt", "looked": looked, "count": len(found), "security": sum(u["security"] for u in found), "names": found[:MOST_NAMED]}


def failed_systemd_units() -> list[dict]:
    """Services that have failed."""
    if IN_CONTAINER or not shutil.which("systemctl"):
        return []
    try:
        out = subprocess.run(
            ["systemctl", "--failed", "--plain", "--no-legend", "--no-pager"],
            capture_output=True, text=True, timeout=10,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    units = [line.split()[0] for line in out.splitlines() if line.strip()]
    if not units:
        return [{"name": "Services", "level": "ok", "detail": "No failed systemd units"}]
    return [{"name": "Services", "level": "warn", "detail": f"Failed: {', '.join(units[:10])}"}]


class _UnixHTTPConnection(http.client.HTTPConnection):
    """An ordinary web request, sent to Docker through a file instead of the network."""

    def __init__(self, socket_path: str):
        """`socket_path` is Docker's file."""
        super().__init__("localhost", timeout=5)
        self.socket_path = socket_path

    def connect(self):
        """Open the connection."""
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(5)
        self.sock.connect(self.socket_path)


MOST_CONTAINERS = 200
HERE_ONLY = ("127.0.0.1", "::1")  # a port opened on one of these can't be reached from other machines
OWN_ADDRESS = ("macvlan", "ipvlan", "qnet")  # the kinds of Docker network that give a container an address on your own network
last_times = {}                   # container id -> (Docker's words about it, what a closer look at it said)


def ask_docker(question: str):
    """What Docker on this machine answers, or None if there's no Docker here or it can't be asked."""
    sock = os.environ.get("DOCKER_SOCKET", "/var/run/docker.sock")
    if not hasattr(socket, "AF_UNIX") or not os.path.exists(sock):
        return None
    try:
        conn = _UnixHTTPConnection(sock)
        conn.request("GET", question)
        answer = json.loads(conn.getresponse().read())
        conn.close()
        return answer
    except (OSError, ValueError, http.client.HTTPException):
        return None


def container_name(c: dict) -> str:
    """What a container is called. One that's being removed may have no name left, so it goes by its id."""
    return (c.get("Names") or [c.get("Id", "?")[:12]])[0].lstrip("/")


def docker_time(text) -> int | None:
    """Docker's "2026-12-20T10:11:12.345Z" as seconds since 1970. None when it's missing, or in the year 1: "never"."""
    try:
        return max(0, calendar.timegm(time.strptime(str(text)[:19], "%Y-%m-%dT%H:%M:%S"))) or None
    except ValueError:
        return None


def closer_look(c: dict) -> dict:
    """When a container last started or stopped, how often Docker has restarted it, and the number it stopped with.

    This takes a question of its own, so it's only asked again when Docker's
    words about the container ("Up 3 hours") have changed.
    """
    ident, words = str(c.get("Id")), str(c.get("Status"))
    if last_times.get(ident, ("",))[0] != words:
        more = ask_docker(f"/containers/{ident}/json")
        more = more if isinstance(more, dict) else {}
        state = more.get("State") or {}
        running = c.get("State") in ("running", "paused")
        last_times[ident] = (words, {"since": docker_time(state.get("StartedAt" if running else "FinishedAt")),
                                     "restarts": more.get("RestartCount") or 0, "exit": None if running else state.get("ExitCode")})
    return last_times[ident][1]


def about_container(c: dict, outside: set[str]) -> dict:
    """What's sent about one container. Never its settings, its labels or its command: people keep passwords in those.

    `outside` holds the Docker networks that are part of your own network. An
    address on any other one only means something inside this machine.
    """
    networks = [n for name, n in ((c.get("NetworkSettings") or {}).get("Networks") or {}).items() if name in outside]
    health = re.search(r"\((healthy|unhealthy|health: starting)\)", c.get("Status") or "")
    ports = {f"{p['PublicPort']}{'/udp' if p.get('Type') == 'udp' else ''}" for p in c.get("Ports") or [] if p.get("PublicPort") and p.get("IP") not in HERE_ONLY}
    return {
        "name": container_name(c)[:80],
        "image": str(c.get("Image") or "")[:120],
        "state": str(c.get("State") or ""),
        "health": health[1].replace("health: ", "") if health else "",
        **closer_look(c),
        "group": str((c.get("Labels") or {}).get("com.docker.compose.project") or "")[:60],
        "addresses": [{"ip": n["IPAddress"], "mac": n.get("MacAddress")} for n in networks if n and n.get("IPAddress")],
        "ports": sorted(ports, key=lambda port: int(port.split("/")[0])),
        "on_host": (c.get("HostConfig") or {}).get("NetworkMode") == "host",  # it uses the machine's own address
    }


def docker_containers() -> tuple[list[dict], dict, list[dict] | None]:
    """If Docker can be asked: unhealthy and restarting containers as problems, how many there are, and the list of them all."""
    containers = ask_docker("/containers/json?all=1")
    if not isinstance(containers, list):  # no Docker, or its way of saying something went wrong
        return [], {}, None
    running = [c for c in containers if c.get("State") == "running"]
    unhealthy = [c for c in running if "(unhealthy)" in (c.get("Status") or "")]
    restarting = [c for c in containers if c.get("State") == "restarting"]

    def names(items):
        """The first few names."""
        return ", ".join(container_name(c) for c in items[:8])

    networks = ask_docker("/networks")
    outside = {str(n.get("Name")) for n in (networks if isinstance(networks, list) else []) if n.get("Driver") in OWN_ADDRESS}
    issues = []
    if restarting:
        issues.append({"name": "Docker", "level": "crit", "detail": f"Restarting: {names(restarting)}"})
    if unhealthy:
        issues.append({"name": "Docker health", "level": "warn", "detail": f"Unhealthy: {names(unhealthy)}"})
    if not issues:
        issues.append({"name": "Docker", "level": "ok", "detail": f"{len(running)} containers running"})
    info = {"Containers": f"{len(running)} running / {len(containers)} total"}
    for gone in set(last_times) - {str(c.get("Id")) for c in containers}:
        del last_times[gone]
    return issues, info, sorted((about_container(c, outside) for c in containers[:MOST_CONTAINERS]), key=lambda c: c["name"])


def neighbours() -> list[dict]:
    """The other devices this machine has talked to lately, and their hardware addresses.

    Box Beacon runs in Docker, where it can't see hardware addresses itself.
    It uses these on the New devices screen to say who made each one.
    """
    lines = (read_file("/proc/net/arp") or "").splitlines()[1:]
    rows = [line.split() for line in lines]
    # The third column is 0x0 for an address that was tried but never answered. The last one is the way to
    # it: docker0 and br-(12 letters) only lead to containers inside this machine, not to other devices.
    return [{"ip": r[0], "mac": r[3]} for r in rows if len(r) >= 6 and r[2] != "0x0" and not re.match(r"docker\d|br-[0-9a-f]{12}$|veth", r[5])][:1024]


# ----------------------------------------------------------------------------- report
def detect_type(model: str | None) -> str:
    """What kind of machine this is: "pi", "linux" or "windows", unless BOXBEACON_TYPE says."""
    if os.environ.get("BOXBEACON_TYPE"):
        return os.environ["BOXBEACON_TYPE"]
    if model and "raspberry pi" in model.lower():
        return "pi"
    if sys.platform.startswith("win"):
        return "windows"
    return "linux"


def build_report(server_url: str) -> dict:
    """Everything that's sent, and nothing else is."""
    model = pi_model()
    name = hostname()
    try:
        load1 = round(os.getloadavg()[0], 2) if not HOST_PROC else round(float(read_file(f"{HOST_PROC}/loadavg").split()[0]), 2)
    except (OSError, AttributeError, ValueError):
        load1 = None

    issues = pi_throttling() + reboot_required() + failed_systemd_units()
    docker_issues, info, containers = docker_containers()
    issues += docker_issues

    return {
        "id": os.environ.get("BOXBEACON_ID") or name,
        "name": os.environ.get("BOXBEACON_NAME") or name,
        "type": detect_type(model),
        "hostname": name,
        "os": os_name(),
        "model": model,
        "ip": local_ip(server_url),
        "uptime_s": int(time.time() - psutil.boot_time()),
        "agent_version": f"python {VERSION}",
        "can_update": CAN_UPDATE,
        "in_docker": IN_CONTAINER,
        "update_problem": update_problem(),
        "metrics": {
            "cpu_percent": psutil.cpu_percent(interval=1),
            "mem_percent": psutil.virtual_memory().percent,
            "temp_c": temperature(),
            "load1": load1,
        },
        "disks": disks(),
        "issues": issues,
        "info": info,
        "containers": containers,
        "neighbours": neighbours(),
        "updates": updates_waiting(),
    }


# ----------------------------------------------------------------------------- saying only what's new
HIGH, A_LOT = 70, 10      # a number this high that has moved this much is worth saying at once
FULL_EVERY = 3600         # everything is sent once an hour anyway, in case something was missed
# These change all the time and never matter much, so they go along with the next message.
CAN_WAIT = {"uptime_s", "load1", "neighbours", "looked"}


def readings(value, name: str = "") -> dict:
    """Every reading in a report by itself: {"metrics.cpu_percent": 7, "disks.0.mount": "/"}."""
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
    can't wait, and nor can anything that isn't a number: a failed service, say.
    """
    before, now = readings(before), readings(now)
    for name in {*before, *now}:
        old, new, parts = before.get(name), now.get(name), name.split(".")
        if old == new or parts[0] in CAN_WAIT or parts[-1] in CAN_WAIT:
            continue
        if is_number(old) and is_number(new):
            if max(old, new) >= HIGH and abs(new - old) >= A_LOT:
                return True
        elif not (is_number(old) and new is None) and not (is_number(new) and old is None):  # a sensor may come and go
            return True
    return False


class Talk:
    """What Box Beacon already knows, so that only the news is sent."""

    def __init__(self):
        """Nothing is known yet, so the first message is everything."""
        self.known: dict = {}   # the last report it has, in full
        self.receipt = ""       # what it gave for that report
        self.spoke = self.full_at = 0.0
        self.quiet = 0          # how long it said this agent may be silent
        self.introduced = set()  # the other devices it has been told about

    def message(self, report: dict, now: float) -> dict | None:
        """What to send now: everything, only what has changed, or None when there's nothing worth saying yet."""
        if not self.receipt or now - self.full_at >= FULL_EVERY:
            return report
        # A look takes a second or two, so "nearly time" counts as time.
        if now - self.spoke < self.quiet - 15 and not worth_saying(self.known, report):
            return None
        changes = {name: value for name, value in report.items() if value != self.known.get(name) and name not in ("uptime_s", "neighbours")}
        strangers = [n for n in report["neighbours"] if (n["ip"], n["mac"]) not in self.introduced]
        if strangers:
            changes["neighbours"] = strangers
        return {"id": report["id"], "since": self.receipt, "changes": changes}

    def tell(self, report: dict, now: float, post) -> dict | None:
        """Send what's new with `post(message)`. Returns the answer, or None when there was nothing worth saying."""
        message, answer = self.message(report, now), {}
        if message is None:
            return None
        if message is not report:
            try:
                answer = post(message)
            except urllib.error.HTTPError as problem:
                if problem.code != 409:  # 409: it doesn't have the report these changes belong to
                    raise
        if not answer.get("receipt"):  # an older Box Beacon doesn't give one: it wants everything, every time
            answer, self.full_at = post(report), now
        self.known, self.receipt, self.spoke = report, str(answer.get("receipt") or ""), now
        self.quiet = min(3600, int(answer.get("quiet_s") or 0))
        self.introduced.update((n["ip"], n["mac"]) for n in report["neighbours"])
        return answer


def send(url: str, token: str, message: dict, insecure: bool) -> dict:
    """Send a message to Box Beacon and return its answer."""
    req = urllib.request.Request(
        url.rstrip("/") + "/api/agent/report",
        data=json.dumps(message, separators=(",", ":")).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}",
                 "User-Agent": f"boxbeacon-agent/{VERSION}"},
        method="POST",
    )
    context = ssl._create_unverified_context() if insecure else None  # noqa: S323 - user opted in
    with urllib.request.urlopen(req, timeout=15, context=context) as resp:
        answer = json.loads(resp.read())
        return answer if isinstance(answer, dict) else {}


# ----------------------------------------------------------------------------- keeping itself up to date
# Box Beacon's answer can say that a newer version is out. All it gives is the
# version's number and the fingerprint the file must have. The file comes from
# the official releases, at the address here, so not even someone who had taken
# over your Box Beacon could make this machine run a program of their own.
#
# This program runs as a user that can't change its own files. So it leaves a
# note and stops, and systemd starts it again. Just before that, systemd runs
# `--update` with the rights to put the new version in place.
OFFICIAL = "https://raw.githubusercontent.com/Demiwargod/BoxBeacon/refs/tags"
CAN_UPDATE = os.environ.get("BOXBEACON_SELF_UPDATE") == "1" and not IN_CONTAINER  # set by the service the installer makes
PROGRAM = Path(__file__).resolve()
NOTE = Path("/run/boxbeacon-agent/update.json")      # which version to fetch
PROBLEM = PROGRAM.with_name("update-problem.json")   # why the last one didn't work
SERVICE_USER = "boxbeacon"
TRY_AGAIN_AFTER = 86400


def parts_of(version) -> tuple[int, ...]:
    """"2.0.10" as (2, 0, 10), so versions compare as numbers. () if it isn't a version."""
    return tuple(int(part) for part in version.split(".")) if re.fullmatch(r"\d{1,4}(\.\d{1,4}){2}", str(version)) else ()


def update_problem(now: float | None = None) -> dict | None:
    """What went wrong with the last new version, for a day. After that it may be tried again."""
    try:
        problem = json.loads(PROBLEM.read_text(encoding="utf-8"))
        fresh = 0 <= (now or time.time()) - problem["at"] < TRY_AGAIN_AFTER and parts_of(problem["version"]) > parts_of(VERSION)
        return {name: str(problem[name])[:300] for name in ("version", "step", "why")} if fresh else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def wanted(update) -> bool:
    """True if what Box Beacon offers makes sense, is newer than this, and hasn't just failed here."""
    if not isinstance(update, dict) or not parts_of(update.get("release")) or not re.fullmatch(r"[0-9a-f]{64}", str(update.get("sha256"))):
        return False
    failed = (update_problem() or {}).get("version") == update.get("version")
    return parts_of(update.get("version")) > parts_of(VERSION) and (update.get("again") is True or not failed)


def fetch(release: str) -> bytes:
    """This program, as it is in an official release."""
    for letter in "vV":  # releases have been named both ways
        try:
            with urllib.request.urlopen(f"{OFFICIAL}/{letter}{release}/agents/python/boxbeacon_agent.py", timeout=20) as answer:
                return answer.read(2_000_000)
        except urllib.error.HTTPError as problem:
            if problem.code != 404:
                raise
    raise ValueError(f"release {release} isn't there")


def try_out(program: Path) -> str:
    """Let a new version send a report, as the user it will run as. Returns "" if that worked, or why it didn't."""
    why = ""
    for _ in range(2):  # twice, in case the network hiccups at just the wrong moment
        try:
            tried = subprocess.run(["runuser", "-u", SERVICE_USER, "--", sys.executable, str(program), "--once"],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=50)
            if tried.returncode == 0:
                return ""
            why = (tried.stdout.strip().splitlines() or ["it didn't say why"])[-1][:200]
        except subprocess.TimeoutExpired:
            why = "it never finished"
        time.sleep(3)
    return why


def install_update() -> None:
    """Fetch the version in the note, check it, try it, and only then put it in place. Run by systemd, as root."""
    try:
        update = json.loads(NOTE.read_text(encoding="utf-8"))
        NOTE.unlink()
    except (OSError, ValueError):
        return  # no note: nothing to do, which is nearly always
    if not wanted(update):
        return
    new, step = PROGRAM.with_name("new-version.py"), "fetch"
    try:
        try:
            data = fetch(update["release"])
        except (OSError, ValueError, http.client.HTTPException) as problem:
            raise ValueError(f"Couldn't fetch {update['version']} from GitHub ({problem}). Check this machine can reach raw.githubusercontent.com.") from None
        step = "check"
        if hashlib.sha256(data).hexdigest() != update["sha256"] or f'\nVERSION = "{update["version"]}"\n'.encode() not in data:
            raise ValueError("The file on GitHub isn't the one Box Beacon expects, so it wasn't used.")
        step = "try"
        new.write_bytes(data)
        os.chmod(new, 0o644)
        why = try_out(new)
        if why:
            raise ValueError(f"{update['version']} was tried and didn't work here ({why}), so the old version was kept.")
        os.replace(new, PROGRAM)
        if PROBLEM.exists():
            PROBLEM.unlink()
        print(f"Updated from {VERSION} to {update['version']}", flush=True)
    except (OSError, ValueError) as problem:
        if new.exists():
            new.unlink()
        PROBLEM.write_text(json.dumps({"version": update["version"], "step": step, "why": str(problem), "at": time.time()}), encoding="utf-8")
        os.chmod(PROBLEM, 0o644)
        print(f"Not updated: {problem}", flush=True)


# ----------------------------------------------------------------------------- running
def main() -> int:
    """Work out what was asked for and do it. Returns 1 if a single report couldn't be sent."""
    parser = argparse.ArgumentParser(description="Box Beacon monitoring agent")
    parser.add_argument("--url", default=os.environ.get("BOXBEACON_URL"))
    parser.add_argument("--token", default=os.environ.get("BOXBEACON_TOKEN"))
    parser.add_argument("--interval", type=int, default=int(os.environ.get("BOXBEACON_INTERVAL") or 60))
    parser.add_argument("--once", action="store_true", help="send one report and exit")
    parser.add_argument("--print", action="store_true", help="print the report instead of sending it")
    parser.add_argument("--update", action="store_true", help="install the version Box Beacon asked for, if any (systemd runs this)")
    args = parser.parse_args()
    insecure = os.environ.get("BOXBEACON_INSECURE", "") == "1"

    if args.update:
        install_update()
        return 0
    if args.print:
        print(json.dumps(build_report(args.url or "http://127.0.0.1"), indent=2))
        return 0
    if not args.url or not args.token:
        parser.error("BOXBEACON_URL and BOXBEACON_TOKEN (or --url / --token) are required")

    if not args.once:
        print(f"Box Beacon agent {VERSION} -> {args.url}, looking every {args.interval}s", flush=True)
    talk, said = Talk(), ""
    while True:
        worked = False
        try:
            answer = talk.tell(build_report(args.url), time.monotonic(), lambda message: send(args.url, args.token, message, insecure))
            worked = True
            if answer and answer.get("status") != said:  # one line when something changes, not one a minute for ever
                said = answer.get("status")
                print(f"{time.strftime('%H:%M:%S')} reporting, status {said}", flush=True)
            if answer and CAN_UPDATE and not args.once and wanted(answer.get("update")):
                NOTE.write_text(json.dumps(answer["update"]), encoding="utf-8")
                print(f"Version {answer['update']['version']} is out: starting again to install it", flush=True)
                return 0
        except Exception as exc:  # keep running if the server is down for a bit
            said = ""
            print(f"{time.strftime('%H:%M:%S')} failed: {exc}", file=sys.stderr, flush=True)
        if args.once:
            return 0 if worked else 1
        time.sleep(max(10, args.interval))


if __name__ == "__main__":
    sys.exit(main())
