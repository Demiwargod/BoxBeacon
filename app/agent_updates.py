"""
Keeping the agents up to date: which one may update itself, and when.

What it does:
    Box Beacon comes with the agent for each kind of computer. After Box Beacon
    updates, the agents out on the network may be older than the ones it now
    has. When one of those reports, the answer says which version to fetch.

    The program itself is never sent from here. The agent fetches it from Box
    Beacon's official releases, at an address built into the agent, and only
    uses it if its fingerprint is the one given here. So neither someone who
    has broken into this Box Beacon, nor someone listening in between, can put
    a program of their own on your computers.

    One goes first. Of each kind, a single agent updates while the others wait
    until it's back and reporting. The agent tries the new version before
    putting it in place, and if that doesn't work it stays as it was and says
    why. The others then stay as they are too, until the next version or until
    someone presses Try again.

What uses it: app/main.py, for every report and for Settings → Agents.
What it needs: the agents that come with Box Beacon, in the agents folder.
"""

from __future__ import annotations

import hashlib
import re
import time
from pathlib import Path

FOLDER = Path(__file__).parent.parent / "agents"
FILES = {"windows": "windows/boxbeacon-secure-agent.ps1", "mac": "mac/boxbeacon_mac_agent.py", "linux": "python/boxbeacon_agent.py",
         "helper-linux": "updates/boxbeacon_updates.py", "helper-windows": "updates/boxbeacon-updates.ps1"}   # the last two install updates (app/update_helpers.py)
OFFICIAL = "https://raw.githubusercontent.com/Demiwargod/BoxBeacon/refs/tags"
VERSION_LINE = re.compile(r"""^\$?VERSION = ['"](\d+\.\d+\.\d+)['"]""", re.MULTILINE | re.IGNORECASE)
WAIT_FOR_THE_FIRST = 15 * 60  # if the first one isn't back by then (a laptop that was closed, say), another goes first


def numbers(version) -> tuple[int, ...]:
    """The version in some text as numbers that can be compared: "secure 2.0.10" -> (2, 0, 10). () if there isn't one."""
    found = re.search(r"(\d{1,4})\.(\d{1,4})\.(\d{1,4})\s*$", str(version or ""))
    return tuple(int(part) for part in found.groups()) if found else ()


class AgentUpdates:
    """The agents this Box Beacon comes with, and which computer may fetch one now."""

    def __init__(self, release: str, allowed, folder: Path = FOLDER):
        """`release` is Box Beacon's own version, `allowed()` says whether Settings lets agents update themselves."""
        self.release, self.allowed = release, allowed
        self.newest: dict[str, dict] = {}
        for kind, name in FILES.items():
            data = (folder / name).read_bytes()
            version = VERSION_LINE.search(data.decode("utf-8"))
            self.newest[kind] = {"version": version.group(1) if version else "", "sha256": hashlib.sha256(data).hexdigest()}
        self.told: dict[str, tuple[str, float]] = {}  # agent -> (its kind, when it was last told to update)
        self.again: set[str] = set()                  # agents to try once more although it didn't work before

    # ------------------------------------------------------------------ looking at one report
    def is_newest(self, kind: str, report: dict) -> bool:
        """True if this agent is the version that comes with this Box Beacon, or a later one."""
        return numbers(report.get("agent_version")) >= numbers(self.newest[kind]["version"])

    def trouble(self, kind: str, report: dict) -> dict | None:
        """What went wrong when this agent tried the newest version: {"step", "why"}. None if nothing has."""
        said = report.get("update_problem")
        if self.is_newest(kind, report) or not isinstance(said, dict) or said.get("version") != self.newest[kind]["version"]:
            return None
        return {"step": str(said.get("step") or "")[:20], "why": str(said.get("why") or "It didn't say why.")[:300]}

    # ------------------------------------------------------------------ whose turn it is
    def _held_back(self, agent: str, kind: str, everyone: dict[str, dict], now: float) -> str:
        """Why this agent has to wait, or "" if it may update now. `everyone` holds the last report of each agent of its kind."""
        if any(self.is_newest(kind, report) for report in everyone.values()):
            return ""  # one has shown the new version works here
        for other, report in everyone.items():
            trouble = self.trouble(kind, report)
            # One that couldn't fetch the file proves nothing about the new version, so the next may try.
            if trouble and trouble["step"] == "try" and other not in self.again:
                return other
        for other, (its_kind, when) in self.told.items():
            if other != agent and its_kind == kind and other in everyone and now - when < WAIT_FOR_THE_FIRST and not self.trouble(kind, everyone[other]):
                return other
        return ""

    def offer(self, agent: str, kind: str, report: dict, everyone: dict[str, dict], now: float | None = None) -> dict | None:
        """What to add to the answer to this agent: the version it should fetch, or None."""
        now = now or time.time()
        if not self.allowed() or kind not in self.newest or not report.get("can_update") or self.is_newest(kind, report):
            self.told.pop(agent, None)
            self.again.discard(agent)
            return None
        if self.trouble(kind, report) and agent not in self.again:
            self.told.pop(agent, None)
            return None
        if self._held_back(agent, kind, everyone, now):
            return None
        # The first time counts: an agent that's told again and again mustn't hold the others up for ever.
        self.told.setdefault(agent, (kind, now))
        return {"release": self.release, **self.newest[kind], "again": agent in self.again}

    def try_again(self, agent: str) -> None:
        """Let an agent have another go at the version that didn't work."""
        self.again.add(agent)

    # ------------------------------------------------------------------ Settings → Agents
    def state(self, agent: str, kind: str, report: dict, everyone: dict[str, dict], name_of, now: float | None = None) -> dict:
        """How up to date one agent is, in words. `name_of(agent)` gives the name of the one it may be waiting for."""
        now = now or time.time()
        newest = self.newest[kind]["version"]
        about = {"version": ".".join(str(part) for part in numbers(report.get("agent_version"))), "newest": newest}
        if self.is_newest(kind, report):
            return {**about, "state": "newest", "words": "Up to date"}
        if report.get("in_docker"):
            return {**about, "state": "by hand", "words": f"Version {newest} is out. This one runs in Docker, so update it there, the way it was installed."}
        if not report.get("can_update"):
            return {**about, "state": "by hand", "words": f"Needs one last update by hand, to {newest}. After that it keeps itself up to date."}
        trouble = self.trouble(kind, report)
        if trouble and agent not in self.again:
            return {**about, "state": "failed", "words": trouble["why"]}
        if not self.allowed():
            return {**about, "state": "off", "words": f"Version {newest} is ready, but automatic updates for agents are off."}
        first = self._held_back(agent, kind, everyone, now)
        if first:
            why = f"didn't work on {name_of(first)}" if self.trouble(kind, everyone[first]) else f"is being tried on {name_of(first)} first"
            return {**about, "state": "waiting", "words": f"{newest} {why}"}
        return {**about, "state": "updating", "words": f"{newest} goes on at its next report"}

    def by_hand(self) -> str:
        """The line that updates a Windows agent too old to do it by itself. (There has never been a Mac agent that old.)

        It only puts the new file in place of the old one. The PC's key, certificate and settings stay.
        """
        return (f"[Net.ServicePointManager]::SecurityProtocol = 'Tls12'; iwr {OFFICIAL}/v{self.release}/agents/{FILES['windows']} -UseBasicParsing "
                "-OutFile \"$env:ProgramData\\BoxBeacon\\SecureAgent\\boxbeacon-secure-agent.ps1\"")
