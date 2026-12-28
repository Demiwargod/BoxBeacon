"""
What differs between the computers Box Beacon runs on: Linux, inside Docker, and Windows, as a service.

Nearly all of Box Beacon is the same on both. The few things that aren't are
kept here, so the rest never has to ask which one it's on:
    ping()        whether an address answers, and how quickly. Each system has
                  a ping command of its own, with its own settings and answers
    neighbours()  the hardware addresses this computer has seen on its network
    how_to()      where the settings file is and how to restart, for the pages
                  that tell someone what to do

What uses it: app/scan.py, app/collectors/ping.py, app/settings.py and app/main.py.
What it needs: the ping command (part of Windows, and put in the Docker image).
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
from pathlib import Path

WINDOWS = os.name == "nt"
NO_WINDOW = 0x08000000 if WINDOWS else 0  # or a black box could flash up on the screen each time

# "time=0.42 ms" on Linux. Windows puts it in its own language ("time<1ms", "Zeit=5ms"), but always has the = or < and the ms.
PING_TIME = re.compile(r"[=<]\s*([\d.]+)\s*ms", re.IGNORECASE)
# "  192.168.1.20          b8-27-eb-12-34-56     dynamic"
WINDOWS_NEIGHBOUR = re.compile(r"^\s*(\d+\.\d+\.\d+\.\d+)\s+((?:[0-9a-f]{2}-){5}[0-9a-f]{2})\b", re.IGNORECASE | re.MULTILINE)


def ping_command(address: str, seconds: int, windows: bool = WINDOWS) -> list[str]:
    """One ping, waiting this long for the answer."""
    if windows:
        return ["ping", "-n", "1", "-w", str(seconds * 1000), address]
    return ["ping", "-c", "1", "-W", str(seconds), address]


def understand_ping(code: int, said: str, windows: bool = WINDOWS) -> tuple[bool, float | None]:
    """Whether it answered, and in how many milliseconds, from what the ping command said.

    Windows says all is well when the router answers "that isn't here", so
    there it only counts with a time or a TTL, which only a real answer has.
    """
    match = PING_TIME.search(said)
    ms = float(match[1]) if match else None
    if windows:
        return code == 0 and (ms is not None or "TTL=" in said.upper()), ms
    return code == 0, ms


async def ping(address: str, seconds: int = 1) -> tuple[bool, float | None]:
    """Ping something once. Returns whether it answered, and in how many milliseconds. Raises RuntimeError if there's no ping command."""
    if not shutil.which("ping"):
        raise RuntimeError("ping command not installed - add a port or url to this target")
    process = await asyncio.create_subprocess_exec(*ping_command(address, seconds), stdout=asyncio.subprocess.PIPE,
                                                   stderr=asyncio.subprocess.STDOUT, creationflags=NO_WINDOW)
    try:
        said, _ = await asyncio.wait_for(process.communicate(), timeout=seconds + 3)
    except asyncio.TimeoutError:
        process.kill()  # still looking up the name, usually
        return False, None
    return understand_ping(process.returncode, said.decode(errors="ignore"))


def read_windows_neighbours(said: str) -> list[dict]:
    """The addresses in what "arp -a" says, without the ones that stand for everybody at once."""
    found = [{"ip": ip, "mac": mac.lower().replace("-", ":")} for ip, mac in WINDOWS_NEIGHBOUR.findall(said)]
    return [one for one in found if not int(one["mac"][:2], 16) & 1]  # an odd first number means a group, not a device


def neighbours(path: str = "/proc/net/arp") -> list[dict]:
    """The hardware addresses this computer has seen. Inside Docker there's hardly any, and on Windows it's the whole network."""
    try:
        if WINDOWS:
            done = subprocess.run(["arp", "-a"], capture_output=True, timeout=10, creationflags=NO_WINDOW)
            return read_windows_neighbours(done.stdout.decode(errors="ignore"))
        lines = Path(path).read_text(encoding="ascii", errors="ignore").splitlines()[1:]
    except (OSError, subprocess.SubprocessError):
        return []
    return [{"ip": parts[0], "mac": parts[3]} for parts in (line.split() for line in lines) if len(parts) >= 6 and parts[2] != "0x0"]


def how_to(windows: bool = WINDOWS) -> dict:
    """For a page that says what to do: which system this is, where the settings file is, and how to start Box Beacon again."""
    if windows:
        return {"windows": True, "env": os.environ.get("BOXBEACON_ENV_FILE") or r"C:\ProgramData\BoxBeacon\config\.env",
                "restart": 'Restart-Service "BoxBeacon"', "where": "in PowerShell, opened as administrator"}
    return {"windows": False, "env": ".env", "restart": "docker compose up -d", "where": "in the Box Beacon folder"}
