"""
Tests for the Updates page: app/patches.py, app/firmware.py, app/api_patches.py,
and what each agent says is waiting.
"""

import datetime
import os
import plistlib
import sqlite3
import time

import pytest

from agents.mac import boxbeacon_mac_agent as mac
from agents.python import boxbeacon_agent as linux
from app.device_types import area_of, sort_device
from app.firmware import ZYXEL, newest_for, zyxel_parts
from app.joins import Joined
from app.models import Check, Device, Status
from app.patches import Patches
from app.settings import Settings

NOW = 1_798_000_000.0


class NoNetwork:
    """Stands in for app/network.py: nothing is behind anything, unless a test says so."""

    def __init__(self, behind=()):
        """`behind` is how many things lose the network with a switch."""
        self.joined = Joined()
        self.joined.behind = lambda _: list(behind)

    def picture(self):
        """The only part the page asks for."""
        return self.joined, {}, {}


@pytest.fixture
def patches(tmp_path):
    """An empty Updates page."""
    return Patches(sqlite3.connect(":memory:"), Settings(tmp_path), NoNetwork(range(12)))


def device(ident="agent:pc", name="PC", category="windows", info=None, updates=None, source="agent") -> Device:
    """A device to put on the page."""
    return Device(id=ident, name=name, category=category, source=source, info=info or {}, updates=updates, checks=[Check("Connection", Status.OK)])


def rows(patches, *devices, reports=None, now=NOW):
    """The page's lines for these devices."""
    listed = [(d, sort_device(d, {}), area_of(sort_device(d, {}).type)) for d in devices]
    return patches.rows(listed, reports or {}, now)


def waiting(by, *names, looked=NOW - 3600, count=None):
    """What an agent says is waiting. A name starting with ! is a security update."""
    found = [{"name": n.lstrip("!"), "security": n.startswith("!")} for n in names]
    return {"by": by, "looked": looked, "count": count or len(found), "security": sum(f["security"] for f in found), "names": found}


# ------------------------------------------------------------------ PCs, Macs and Linux
def test_what_agents_say_is_waiting(patches):
    pc, pi, laptop, old = device(), device("agent:pi", "Pi", "pi"), device("agent:mac", "MacBook", "mac"), device("agent:old", "Old till")
    reports = {"agent:pc": {"os": "Windows 11", "updates": waiting("windows", "!KB1", "KB2")}, "agent:pi": {"os": "Debian 12", "updates": waiting("apt", "vim", count=1)},
               "agent:mac": {"os": "macOS 26.1", "updates": waiting("macos", "macOS Tahoe 26.2")}, "agent:old": {"os": "Windows 10"}}
    found = {r["name"]: r for r in rows(patches, pc, pi, laptop, old, reports=reports)}
    assert (found["PC"]["why"], found["PC"]["title"], found["PC"]["now"], found["PC"]["names"]) == ("security", "2 Windows updates", "1 of them for security", ["KB1", "KB2"])
    assert (found["Pi"]["why"], found["Pi"]["title"]) == ("update", "1 package") and found["MacBook"]["title"] == "macOS Tahoe 26.2"
    assert found["Old till"]["why"] == "unknown" and found["Old till"]["title"] == "Its agent is too old to say" and "Agents" in found["Old till"]["how"][-1]
    assert [r["name"] for r in rows(patches, old, pi, pc, reports=reports)] == ["PC", "Pi", "Old till"]  # worst first


def test_a_restart_that_is_waiting_comes_before_the_rest(patches):
    reports = {"agent:pc": {"os": "Windows 11", "restart_pending": True, "restart_reasons": ["Windows Update"], "updates": waiting("windows")}}
    assert [(r["why"], r["title"], r["now"]) for r in rows(patches, device(), reports=reports)] == [("restart", "Installed, needs a restart", "Windows Update")]
    reports["agent:pc"]["updates"] = waiting("windows", "!KB3")
    assert [r["why"] for r in rows(patches, device(), reports=reports)] == ["security", "restart"]
    pi = {"agent:pi": {"issues": [{"name": "Reboot", "level": "warn", "detail": "Updates installed - reboot required"}], "updates": waiting("apt")}}
    assert [r["why"] for r in rows(patches, device("agent:pi", "Pi", "pi"), reports=pi)] == ["restart"]


def test_a_machine_that_never_looks_is_not_called_up_to_date(patches):
    fresh, stale = ({"agent:pc": {"updates": waiting("apt", looked=NOW - days * 86400)}} for days in (2, 30))
    assert rows(patches, device(), reports=fresh)[0]["why"] == "ok" and rows(patches, device(), reports=stale)[0]["why"] == "unknown"
    for unsaid in (None, 0):
        never = rows(patches, device(), reports={"agent:pc": {"updates": waiting("windows", looked=unsaid)}})[0]
        assert (never["why"], never["title"]) == ("unknown", "Hasn't looked for updates yet")


@pytest.mark.parametrize("odd", [7, "x", [], {"by": "cron"}, {"by": "apt", "names": 3, "count": "many"}, {"by": "windows", "names": [1, None, {"name": None}], "count": -4}])
def test_odd_reports_never_break_the_page(patches, odd):
    assert rows(patches, device(), reports={"agent:pc": {"updates": odd, "issues": 4, "restart_reasons": 9, "os": ["x"]}})


def test_waiting_since_is_when_it_was_first_seen(patches):
    one = {"agent:pc": {"updates": waiting("windows", "KB1")}}
    rows(patches, device(), reports=one, now=NOW - 9 * 86400)
    both = {"agent:pc": {"updates": waiting("windows", "KB1", "KB2")}}
    assert rows(patches, device(), reports=both)[0]["since"] == NOW - 9 * 86400            # the oldest of the two
    assert rows(patches, device(), reports={"agent:pc": {"updates": waiting("windows", "KB2")}})[0]["since"] == NOW  # KB1 has been installed


# ------------------------------------------------------------------ things with a connection, and switches
def test_unifi_qnap_and_home_assistant_say_so_themselves(patches):
    ap = device("unifi:unifi:aa", "Lounge", "network", {"Model": "U6 Pro"}, [{"name": "Firmware", "new": "", "now": "6.6.77"}], "unifi:unifi")
    nas = device("qnap:nas", "NAS", "qnap", {"Model": "TS-464"}, [{"name": "Firmware", "new": "5.2.8", "now": "5.2.7"}], "qnap:nas")
    ha = device("homeassistant:ha", "Home Assistant", "homeassistant", {}, [{"name": "Zigbee2MQTT", "new": "2.7.2", "now": "2.7.0"}, {"name": "Core", "new": "2026.12.2", "now": ""}], "homeassistant:ha")
    done = device("unifi:unifi:bb", "Landing", "network", {"Firmware": "6.6.77"}, [], "unifi:unifi")
    found = rows(patches, ap, nas, ha, done)
    assert {(r["name"], r["title"], r["now"], r["area"]) for r in found} == {
        ("Lounge", "Newer firmware", "You have 6.6.77", "hardware"), ("NAS", "Firmware 5.2.8", "You have 5.2.7", "hardware"), ("Home Assistant", "Zigbee2MQTT 2.7.2", "You have 2.7.0", "software"),
        ("Home Assistant", "Core 2026.12.2", "Ready in Home Assistant", "software"), ("Landing", "Up to date", "6.6.77", "hardware")}
    assert next(r for r in found if r["name"] == "Lounge")["behind"] == 12


def test_switch_firmware_is_compared_with_the_list(patches):
    def switch(version, make="Zyxel"):
        """A switch with this version on it."""
        return rows(patches, device("switch:aa", "Core", "network", {"Make": make, "Model": "GS1900-48HP", "Firmware": version}, source="switch:aa"))[0]
    behind = switch("2.80(ABTQ.0)")
    assert behind["why"] == "security" and behind["new"] == "2.90(ABTQ.4)" and "CVE-2026-107441" in behind["note"] and "GS1900-48HPv2" in behind["how"][0] and behind["link"].startswith("https://www.zyxel.com/")
    nearly = switch("2.90(ABTQ.3)")
    assert nearly["why"] == "security" and "CVE-2026-124634" in nearly["note"], "the worse hole was already closed in this one"
    assert switch("2.90(ABTQ.4)")["why"] == "ok" and switch("2.90(ABTQ.4)C0")["why"] == "ok" and switch("3.00(ABTQ.0)")["why"] == "ok"
    assert switch("4.70(ZZZZ.1)")["why"] == "unknown" and switch("2.80(ABTQ.0)", "Cisco")["why"] == "unknown" and switch("")["why"] == "unknown"


def test_the_firmware_list_reads_properly():
    for letters, (model, version, holes) in ZYXEL.items():
        assert zyxel_parts(version)[0] == letters and model.startswith("GS"), letters
        assert [fixed_in for fixed_in, _, _ in holes] == sorted(fixed_in for fixed_in, _, _ in holes) and holes[-1][0] == zyxel_parts(version)[1], "the newest closes the last of them"
        assert all("CVE-" in why and notice.startswith("https://www.zyxel.com/") for _, why, notice in holes), letters
    assert newest_for("Zyxel", "rubbish") is None


def test_cameras_cannot_say_so_a_person_looks(patches):
    camera = device("watched:added:w-1", "Drive camera", "service", {"Address": "192.168.1.211"}, source="watched:added")
    assert rows(patches, camera)[0]["why"] == "unknown"
    patches.settings.looked_at(camera.id, True)
    now = time.time()
    assert rows(patches, camera, now=now)[0]["why"] == "ok" and rows(patches, camera, now=now + 100 * 86400)[0]["why"] == "unknown"  # it wears off


def test_whatever_heading_its_under_a_person_looks(patches):
    """Cameras are under CCTV and desk phones under Phones and tablets, and both still get updates. A smart plug isn't worth a line."""
    found = rows(patches, *(device(f"watched:added:{n}", name, "service", {"Address": f"192.168.1.{n}"}, source="watched:added") for n, name in enumerate(("Yard camera", "Office NVR", "Desk phone", "Office printer", "Smart plug"), 20)))
    assert {r["name"]: (r["kind"], r["area"]) for r in found} == {"Yard camera": ("Camera", "hardware"), "Office NVR": ("Recorder", "hardware"), "Desk phone": ("Desk phone", "hardware"), "Office printer": ("Printer", "hardware")}


def test_a_printer_says_which_version_it_has(patches):
    printer = device("watched:added:p", "Office printer", "service", {"Address": "192.168.1.30", "Firmware": "1.55"}, source="watched:added")
    (row,) = rows(patches, printer)
    assert (row["why"], row["now"], row["title"]) == ("unknown", "1.55", "It can't say if there's a newer version")


# ------------------------------------------------------------------ skipping, through the web server
def test_skipping_lasts_until_there_is_something_newer(client, auth):
    from app import main
    token = {"Authorization": f"Bearer {main.cfg['agents']['token']}"}
    report = {"id": "patchy", "name": "Patchy", "type": "windows", "os": "Windows 11", "metrics": {}, "disks": [], "updates": waiting("windows", "!KB1", looked=time.time())}
    client.post("/api/agent/report", headers=token, json=report)

    def line():
        """Its line on the page."""
        return next(r for r in client.get("/api/patches", headers=auth).json()["rows"] if r["name"] == "Patchy")
    before = client.get("/api/patches", headers=auth).json()["counts"]["security"]
    assert before == client.get("/api/state", headers=auth).json()["menu"]["security"] >= 1 and not line()["skipped"]
    assert client.post("/api/patches/skip", headers=auth, json={"key": line()["key"], "skip": True}).json()["counts"]["security"] == before - 1
    assert line()["skipped"]
    client.post("/api/agent/report", headers=token, json={**report, "updates": waiting("windows", "!KB1", "!KB2", looked=time.time())})
    assert not line()["skipped"]  # there's something new, so it's back
    assert client.post("/api/patches/skip", headers=auth, json={"key": "nothing", "skip": True}).status_code == 404
    assert client.post("/api/patches/looked", headers=auth, json={"device": "nobody", "looked": True}).status_code == 404
    client.delete("/api/devices/agent:patchy", headers=auth)


# ------------------------------------------------------------------ what the agents find
APT = """Listing...
libssl3/stable-security 3.0.18-1~deb12u1 arm64 [upgradable from: 3.0.17-1~deb12u2]
vim/stable 2:9.0.1378-2 arm64 [upgradable from: 2:9.0.1378-1]
curl/noble-updates,noble-security 8.5.0-2 amd64 [upgradable from: 8.5.0-1]
WARNING: apt does not have a stable CLI interface.
"""


def test_the_linux_agent_reads_apts_list(monkeypatch, tmp_path):
    assert linux.apt_updates(APT)[0] == {"name": "curl", "security": True, "new": "8.5.0-2", "now": "8.5.0-1"} and [u["name"] for u in linux.apt_updates(APT)] == ["curl", "libssl3", "vim"]
    lists, installed = tmp_path / "var/lib/apt/lists", tmp_path / "var/lib/dpkg/status"
    (lists / "partial").mkdir(parents=True)
    installed.parent.mkdir(parents=True)
    installed.write_text("")
    (lists / "lock").write_text("")
    (lists / "deb.debian.org_dists_trixie_InRelease").write_text("")
    asked = []

    def run(command, **_):
        """Stands in for apt."""
        asked.append(command)
        return type("Done", (), {"stdout": APT, "returncode": 0})()
    monkeypatch.setattr(linux.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(linux.subprocess, "run", run)
    monkeypatch.setattr(linux, "HOST_ROOT", str(tmp_path))
    monkeypatch.setattr(linux, "host_path", lambda path: str(tmp_path) + path)
    monkeypatch.setitem(linux.last_updates, "at", None)
    found = linux.updates_waiting()
    assert (found["count"], found["security"], len(found["names"])) == (3, 2, 3) and abs(found["looked"] - time.time()) < 60
    assert asked[0][:3] == ["chroot", str(tmp_path), "apt"], "in Docker, it's the machine's own apt that's asked"
    assert linux.updates_waiting() == found and len(asked) == 1, "and it's asked again only after six hours"
    monkeypatch.setitem(linux.last_updates, "at", time.monotonic() - 7 * 3600)
    linux.updates_waiting()
    assert len(asked) == 2
    os.utime(installed, (time.time() + 60, time.time() + 60))      # somebody has just installed something
    linux.updates_waiting()
    assert len(asked) == 3
    (lists / "deb.debian.org_dists_trixie_InRelease").unlink()
    assert linux.updates_waiting()["looked"] is None, "with no lists there, it has never looked"
    assert not any(word in " ".join(command) for command in asked for word in ("install", "upgrade ", "update "))


def test_the_agent_in_docker_has_another_way_but_never_leaves_any_out(monkeypatch, tmp_path):
    """If the machine's own apt can't be started from inside, the container's reads its lists. But not lists it would skip."""
    lists = tmp_path / "lists"
    lists.mkdir()
    (lists / "deb.debian.org_dists_trixie_main_binary-arm64_Packages").write_text("")

    def run(command, **_):
        """Stands in for a Docker that doesn't allow chroot."""
        if command[0] == "chroot":
            raise PermissionError("not allowed")
        assert f"Dir={tmp_path}" in command
        return type("Done", (), {"stdout": APT, "returncode": 0})()
    monkeypatch.setattr(linux.subprocess, "run", run)
    monkeypatch.setattr(linux, "HOST_ROOT", str(tmp_path))
    assert len(linux.ask_apt(lists)) == 3
    (lists / "archive.ubuntu.com_dists_resolute-security_main_binary-amd64v3_Packages").write_text("")
    assert linux.ask_apt(lists) is None, "saying nothing is better than saying there's one update when there are ninety-seven"


def test_a_machine_without_apt_says_nothing(monkeypatch):
    monkeypatch.setattr(linux, "host_path", lambda path: "/nowhere" + path)
    assert linux.updates_waiting() is None


def test_the_mac_agent_reads_what_macos_has_noted():
    notes = plistlib.loads(plistlib.dumps({"LastSuccessfulDate": datetime.datetime(2026, 12, 23, 6, 0), "RecommendedUpdates": [
        {"Display Name": "macOS Tahoe 26.2", "Display Version": "26.2", "Identifier": "x"}, {"Display Name": "Safari", "Display Version": "26.2"}, {"Display Name": "Background Security Improvement"}, "odd"]}))
    found = mac.updates_waiting(notes)
    assert found["count"] == 3 and found["security"] == 1 and [u["name"] for u in found["names"]] == ["macOS Tahoe 26.2", "Safari 26.2", "Background Security Improvement"] and found["looked"] == 1798005600
    assert mac.updates_waiting({}) == {"by": "macos", "looked": None, "count": 0, "security": 0, "names": []}


def test_an_older_agent_only_updates_soon_if_it_can(patches):
    """Agents from 2.0.0 onwards fetch the new version themselves, unless that's switched off. Ones from before can't."""
    said = lambda **report: rows(patches, device(), reports={"agent:pc": report})[0]["title"]  # noqa: E731
    assert said(can_update=True) == "Its agent is an older one, and updates itself soon"
    assert said() == "Its agent is too old to say"
    patches.settings.values["agent_updates"] = False
    assert said(can_update=True) == "Its agent is too old to say"
    assert said(can_update=True, updates=None) == "It can't say", "a new agent on a system that won't answer"
