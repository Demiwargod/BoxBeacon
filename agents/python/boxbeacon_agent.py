#!/usr/bin/env python3
"""
Box Beacon agent for Raspberry Pi and Linux (also works on macOS and Windows).

It collects CPU, memory, temperature, disk space and a few health checks,
then POSTs them to your Box Beacon server every minute. Only needs `psutil`.

Settings come from environment variables (or the matching --options):

    BOXBEACON_URL        http://192.168.1.50:8080        (required)
    BOXBEACON_TOKEN      the AGENT_TOKEN from the server (required)
    BOXBEACON_ID         unique id, default = hostname
    BOXBEACON_NAME       display name, default = hostname
    BOXBEACON_TYPE       pi | linux | windows | qnap      (auto-detected)
    BOXBEACON_INTERVAL   seconds between reports, default 60
    BOXBEACON_DISKS      extra mount points to watch, comma separated
    BOXBEACON_INSECURE   1 = don't verify HTTPS certificate

Running inside Docker? Mount the host in read-only and tell the agent where:
    HOST_PROC=/host/proc  HOST_SYS=/host/sys  HOST_ROOT=/host/root
"""

from __future__ import annotations

import argparse
import glob
import http.client
import json
import os
import platform
import shutil
import socket
import ssl
import subprocess
import sys
import time
import urllib.request

import psutil

VERSION = "0.2.0"

HOST_PROC = os.environ.get("HOST_PROC", "")
HOST_SYS = os.environ.get("HOST_SYS", "/sys")
HOST_ROOT = os.environ.get("HOST_ROOT", "")
IN_CONTAINER = bool(HOST_PROC)
if HOST_PROC:
    psutil.PROCFS_PATH = HOST_PROC  # read the host's numbers, not the container's

REAL_FILESYSTEMS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "f2fs", "ntfs", "vfat", "exfat", "apfs", "hfs"}


# ----------------------------------------------------------------------------- helpers
def read_file(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            return fh.read().strip().strip("\x00")
    except OSError:
        return None


def host_path(path: str) -> str:
    return f"{HOST_ROOT}{path}" if HOST_ROOT else path


def hostname() -> str:
    if HOST_ROOT:
        name = read_file(host_path("/etc/hostname"))
        if name:
            return name
    return socket.gethostname().split(".")[0]


def os_name() -> str:
    release = read_file(host_path("/etc/os-release")) or ""
    for line in release.splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip('"')
    return f"{platform.system()} {platform.release()}"


def pi_model() -> str | None:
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
    extra = [d.strip() for d in os.environ.get("BOXBEACON_DISKS", "").split(",") if d.strip()]
    mounts: list[str] = []
    if IN_CONTAINER:
        mounts = ["/", *extra]
    else:
        for part in psutil.disk_partitions(all=False):
            if part.fstype.lower() not in REAL_FILESYSTEMS:
                continue
            if part.mountpoint.startswith(("/boot", "/snap", "/var/lib/docker")):
                continue
            mounts.append(part.mountpoint)
        mounts += [m for m in extra if m not in mounts]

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
    for path in ("/run/reboot-required", "/var/run/reboot-required"):
        if os.path.exists(host_path(path)):
            return [{"name": "Reboot", "level": "warn", "detail": "Updates installed - reboot required"}]
    return []


def failed_systemd_units() -> list[dict]:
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
    def __init__(self, socket_path: str):
        super().__init__("localhost", timeout=5)
        self.socket_path = socket_path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(5)
        self.sock.connect(self.socket_path)


def docker_containers() -> tuple[list[dict], dict]:
    """If the Docker socket is visible, report unhealthy / restarting containers."""
    sock = os.environ.get("DOCKER_SOCKET", "/var/run/docker.sock")
    if not hasattr(socket, "AF_UNIX") or not os.path.exists(sock):
        return [], {}
    try:
        conn = _UnixHTTPConnection(sock)
        conn.request("GET", "/containers/json?all=1")
        containers = json.loads(conn.getresponse().read())
        conn.close()
    except (OSError, ValueError, http.client.HTTPException):
        return [], {}

    running = [c for c in containers if c.get("State") == "running"]
    unhealthy = [c for c in running if "(unhealthy)" in c.get("Status", "")]
    restarting = [c for c in containers if c.get("State") == "restarting"]

    def names(items):
        return ", ".join(c["Names"][0].lstrip("/") for c in items[:8])

    issues = []
    if restarting:
        issues.append({"name": "Docker", "level": "crit", "detail": f"Restarting: {names(restarting)}"})
    if unhealthy:
        issues.append({"name": "Docker health", "level": "warn", "detail": f"Unhealthy: {names(unhealthy)}"})
    if not issues:
        issues.append({"name": "Docker", "level": "ok", "detail": f"{len(running)} containers running"})
    info = {"Containers": f"{len(running)} running / {len(containers)} total"}
    return issues, info


def neighbours() -> list[dict]:
    """The other devices this machine has talked to lately, and their hardware addresses.

    Box Beacon runs in Docker, where it can't see hardware addresses itself.
    It uses these on the New devices screen to say who made each one.
    """
    lines = (read_file("/proc/net/arp") or "").splitlines()[1:]
    rows = [line.split() for line in lines]
    # The third column is 0x0 for an address that was tried but never answered.
    return [{"ip": r[0], "mac": r[3]} for r in rows if len(r) >= 6 and r[2] != "0x0"][:1024]


# ----------------------------------------------------------------------------- report
def detect_type(model: str | None) -> str:
    if os.environ.get("BOXBEACON_TYPE"):
        return os.environ["BOXBEACON_TYPE"]
    if model and "raspberry pi" in model.lower():
        return "pi"
    if sys.platform.startswith("win"):
        return "windows"
    return "linux"


def build_report(server_url: str) -> dict:
    model = pi_model()
    name = hostname()
    try:
        load1 = round(os.getloadavg()[0], 2) if not HOST_PROC else round(float(read_file(f"{HOST_PROC}/loadavg").split()[0]), 2)
    except (OSError, AttributeError, ValueError):
        load1 = None

    issues = pi_throttling() + reboot_required() + failed_systemd_units()
    docker_issues, info = docker_containers()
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
        "metrics": {
            "cpu_percent": psutil.cpu_percent(interval=1),
            "mem_percent": psutil.virtual_memory().percent,
            "temp_c": temperature(),
            "load1": load1,
        },
        "disks": disks(),
        "issues": issues,
        "info": info,
        "neighbours": neighbours(),
    }


def send(url: str, token: str, report: dict, insecure: bool) -> str:
    req = urllib.request.Request(
        url.rstrip("/") + "/api/agent/report",
        data=json.dumps(report).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}",
                 "User-Agent": f"boxbeacon-agent/{VERSION}"},
        method="POST",
    )
    context = ssl._create_unverified_context() if insecure else None  # noqa: S323 - user opted in
    with urllib.request.urlopen(req, timeout=15, context=context) as resp:
        return json.loads(resp.read()).get("status", "?")


def main() -> None:
    parser = argparse.ArgumentParser(description="Box Beacon monitoring agent")
    parser.add_argument("--url", default=os.environ.get("BOXBEACON_URL"))
    parser.add_argument("--token", default=os.environ.get("BOXBEACON_TOKEN"))
    parser.add_argument("--interval", type=int, default=int(os.environ.get("BOXBEACON_INTERVAL", 60)))
    parser.add_argument("--once", action="store_true", help="send one report and exit")
    parser.add_argument("--print", action="store_true", help="print the report instead of sending it")
    args = parser.parse_args()
    insecure = os.environ.get("BOXBEACON_INSECURE", "") == "1"

    if args.print:
        print(json.dumps(build_report(args.url or "http://127.0.0.1"), indent=2))
        return
    if not args.url or not args.token:
        parser.error("BOXBEACON_URL and BOXBEACON_TOKEN (or --url / --token) are required")

    print(f"Box Beacon agent {VERSION} -> {args.url} every {args.interval}s", flush=True)
    while True:
        try:
            status = send(args.url, args.token, build_report(args.url), insecure)
            print(f"{time.strftime('%H:%M:%S')} sent, status {status}", flush=True)
        except Exception as exc:  # keep running if the server is down for a bit
            print(f"{time.strftime('%H:%M:%S')} failed: {exc}", flush=True)
        if args.once:
            break
        time.sleep(max(10, args.interval))


if __name__ == "__main__":
    main()
