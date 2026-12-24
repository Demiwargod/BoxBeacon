"""
Containers: the programs running in Docker on your machines, listed under the machine they run on.

What it does:
    A container is a program in a box of its own, sharing one machine with
    others, much like a virtual machine on a host. The Raspberry Pi and Linux
    agent asks Docker which ones there are and sends their names, images,
    health, addresses and ports. This turns that into the list shown on
    Software → Containers, on the machine's own page and on the Map.

    Containers aren't devices of their own: they don't count towards the
    number of devices, and one that's failing shows as a problem on its
    machine (the agent's "Docker" check), so there's one alert, not two.

    A report can come from an agent someone wrote themselves, so nothing about
    its shape is taken for granted.

What uses it: app/main.py (the menu and GET /api/containers), and app/network.py (the Map).
What it needs: app/scan.py, app/thresholds.py and app/models.py.
"""

from __future__ import annotations

import ipaddress
import re

from .device_types import address_of
from .models import Device, natural_key
from .scan import tidy_mac
from .thresholds import number, objects

MOST = 200
START = "container:"                            # how a container's id on the Map begins
ORDINARY_ENDS = {None, 0, 137, 143}             # the numbers a container stops with when it finishes, or is told to stop
PORT = re.compile(r"^\d{1,5}(/udp)?$")
QUIET = ("down", "offline")                     # the stages of a machine that isn't answering


def container_id(host_id: str, name: str) -> str:
    """The id of a container on the Map."""
    return f"{START}{host_id}|{name}"


def is_container(one: str) -> bool:
    """True for the id of a container."""
    return one.startswith(START)


def how_it_is(state: str, health: str, end) -> tuple[str, str]:
    """A container's stage and the words for it: ("warn", "Unhealthy")."""
    if state == "running":
        return {"unhealthy": ("warn", "Unhealthy"), "starting": ("unknown", "Starting")}.get(health, ("ok", "Running"))
    if state == "restarting":
        return "crit", "Keeps restarting"
    if state == "dead":
        return "crit", "Broken"
    if state == "exited":
        return "offline", "Stopped" if end in ORDINARY_ENDS else f"Stopped, error {end}"
    return "offline", {"paused": "Paused", "created": "Never started", "removing": "Being removed"}.get(state, "Not running")


def address_in(entry: dict) -> str:
    """One of a container's addresses, or "" if it isn't one."""
    try:
        return str(ipaddress.ip_address(str(entry.get("ip"))))
    except ValueError:
        return ""


def containers_in(report: dict) -> list[dict] | None:
    """The containers in an agent's report, in name order. None if it says nothing about them: no Docker there, or an older agent."""
    if not isinstance(report.get("containers"), list):
        return None
    found = {}
    for c in objects(report["containers"], MOST):
        name = str(c.get("name") or "").strip()[:80]
        if not name or name in found:
            continue
        since, end, places = number(c.get("since")), number(c.get("exit")), objects(c.get("addresses"), 10)
        stage, words = how_it_is(str(c.get("state") or ""), str(c.get("health") or ""), int(end) if end is not None else None)
        found[name] = {
            "name": name, "image": str(c.get("image") or "")[:120], "stage": stage, "words": words,
            "since": since if since and since > 0 else None, "restarts": int(number(c.get("restarts")) or 0), "group": str(c.get("group") or "")[:60],
            "addresses": [a for a in map(address_in, places) if a], "macs": sorted({tidy_mac(a.get("mac")) for a in places} - {""}),
            "ports": [p for p in (c.get("ports") if isinstance(c.get("ports"), list) else [])[:50] if isinstance(p, str) and PORT.match(p)],
            "on_host": c.get("on_host") is True,
        }
    return sorted(found.values(), key=lambda c: natural_key(c["name"]))


def door_of(device: Device) -> tuple[str, str]:
    """The address and port a simple check looks at: ("192.168.1.40", "3000"). Web pages without a port are on 80 or 443."""
    where = address_of(device).split("/")[0]
    host, _, port = where.partition(":")
    if not port and device.info.get("URL"):
        port = "443" if str(device.info["URL"]).startswith("https:") else "80"
    return host, port


def checks_on(host_address: str, containers: list[dict], devices: list[Device]) -> dict[str, list[dict]]:
    """The simple checks that look at each of these containers, by its name: a web page or a port that a container answers on."""
    by_address = {address: c["name"] for c in containers for address in c["addresses"]}
    by_port = {port.split("/")[0]: c["name"] for c in containers for port in c["ports"]}
    found: dict[str, list[dict]] = {}
    for device in devices:
        address, port = door_of(device)
        name = by_address.get(address) or (by_port.get(port) if address and address == host_address else None)
        if name:
            found.setdefault(name, []).append({"id": device.id, "name": device.name})
    return found


def hosts_view(rows: list[tuple], reports: dict[str, dict]) -> list[dict]:
    """Every machine with Docker and the containers on it, for the pages.

    `rows` is every device with its type and stage, from app/main.py's
    classified(). When a machine has stopped answering, nobody knows how its
    containers are, so they say so rather than showing how they were.
    """
    simple = [device for device, *_ in rows if device.category == "service"]
    hosts = []
    for device, _, _, stage, *_ in rows:
        found = containers_in(reports.get(device.id) or {})
        if found is None:
            continue
        if stage in QUIET:
            found = [{**c, "stage": "unknown", "words": "Not known", "since": None} for c in found]
        address = address_of(device)
        checks = checks_on(address, found, simple)
        hosts.append({"id": device.id, "name": device.name, "stage": stage, "address": address, "os": device.info.get("OS", ""), "heard": device.last_seen,
                      "containers": [{**c, "checks": checks.get(c["name"], [])} for c in found]})
    return hosts


def counts(hosts: list[dict]) -> dict:
    """For the menu: how many machines and containers there are, how many need a look, and how bad the worst is, in all and on each machine."""
    def bad_in(some: list[dict]) -> dict:
        """How many containers need a look on these machines."""
        bad = [c["stage"] for host in some for c in host["containers"] if c["stage"] in ("warn", "crit")]
        return {"bad": len(bad), "worst": "crit" if "crit" in bad else "warn" if bad else ""}
    return {"hosts": len(hosts), "all": sum(len(host["containers"]) for host in hosts), **bad_in(hosts), "machines": [{"id": host["id"], "name": host["name"], **bad_in([host])} for host in hosts]}
