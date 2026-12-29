"""
What goes in each spreadsheet: its headings, and a row for each thing.

What it does:
    Gathers the same facts the pages show, as plain rows: every device, smart
    thing, issue, event, waiting update, switch port, dropout and speed test, or
    one graph's readings. Nothing here is worked out afresh, so a spreadsheet never says
    anything different from the page it came from.

What uses it: app/api_reports.py, which makes the files.
What it needs: the parts of Box Beacon named in Lists().
"""

from __future__ import annotations

import time

from .device_types import AREAS, TYPES, address_of
from .history import RANGES
from .spreadsheets import when

WORDS = {"ok": "OK", "warn": "Warning", "crit": "Critical", "purple": "Critical", "down": "Down", "offline": "Offline", "unknown": "Not known", "new": "New"}
WHY = {"security": "Security update", "restart": "Restart waiting", "update": "Update", "unknown": "Can't say", "ok": "Up to date"}


class Lists:
    """One function for each spreadsheet. Each gives (headings, rows)."""

    def __init__(self, classified, issues, store, patches, network, building, internet, history, made_by, mac_of):
        """`classified()` is every device with its type, `patches()` the Updates page, and the last two are from app/main.py."""
        self.classified, self.issues, self.store, self.patches = classified, issues, store, patches
        self.network, self.building, self.internet, self.history, self.made_by, self.mac_of = network, building, internet, history, made_by, mac_of

    def all(self) -> dict:
        """Every list by the name in its address."""
        return {"devices": self.devices, "smart": self.smart, "issues": self.issue_list, "events": self.events, "updates": self.updates, "ports": self.ports, "internet": self.internet_list, "readings": self.readings}

    def devices(self) -> tuple[list[str], list]:
        """Every device that's watched."""
        joined, _, facts = self.network.picture()
        rows = []
        for device, kind, area, stage, since, _ in self.classified():
            made, place = self.made_by(device, kind.type), self.network.where(device.id, joined, facts)
            rows.append([device.name, AREAS[area][0], TYPES[kind.type][0], made["maker"], made["model"], address_of(device), self.mac_of(device), WORDS[stage], "" if stage == "ok" else device.summary, when(since),
                         place["to_name"], place["port"], when(device.last_seen)])
        return ["Name", "Heading", "Type", "Make", "Model", "Address", "MAC address", "Status", "Problem", "Since", "Connected to", "Port", "Last heard from"], rows

    def smart(self) -> tuple[list[str], list]:
        """Every smart thing, with the room it's in and what it's using."""
        view = self.building.view()
        rooms = {room["id"]: (floor["name"], room["name"]) for floor in view["floors"] for room in floor["rooms"]}
        rows = []
        for thing in view["things"]:
            if thing["group"] == "smart":
                state = "Not answering" if thing["stage"] in ("down", "offline") else "On" if thing["on"] else "Off" if thing["on"] is False else WORDS[thing["stage"]]
                rows.append([thing["name"], thing["kind"], thing["maker"], thing["model"], *rooms.get(thing["at"], ("", "")), state, when(thing["since"]), thing.get("watts"), thing.get("today_wh"), thing["address"]])
        return ["Name", "Type", "Make", "Model", "Floor", "Room", "State", "Since", "Using now, W", "Used today, Wh", "Address"], rows

    def issue_list(self) -> tuple[list[str], list]:
        """Every open issue, and those resolved in the last month."""
        now = time.time()
        return ["Number", "Device", "What", "Details", "How bad", "Status", "Opened", "Closed", "Lasted, minutes", "Looked after by", "Comments", "Times it came back"], [
            [i["id"], i["device_name"], i["check_name"], i["detail"], WORDS[i["level"]], i["status"].capitalize(), when(i["opened"]), when(i["closed"]), round(((i["closed"] or now) - i["opened"]) / 60),
             i["owner"], i["comments"], i["returned"]] for i in self.issues.listing(now)]

    def events(self) -> tuple[list[str], list]:
        """The last 5,000 changes."""
        return ["When", "Device", "Was", "Became", "What it said"], [
            [when(e["ts"]), e["device_name"], WORDS.get(e["old_status"], e["old_status"]), WORDS.get(e["new_status"], e["new_status"]), e["summary"]] for e in self.store.events(5000)]

    def updates(self) -> tuple[list[str], list]:
        """What's waiting to be installed, on everything."""
        return ["Device", "What", "Kind", "Title", "Version now", "New version", "Waiting since", "Names", "Skipped"], [
            [u["name"], u["kind"], WHY.get(u["why"], u["why"]), u["title"], u["now"], u["new"], when(u["since"]), ", ".join(str(n.get("name", n)) if isinstance(n, dict) else str(n) for n in u["names"]), u["skipped"]]
            for u in self.patches()["rows"]]

    def ports(self) -> tuple[list[str], list]:
        """Every port of every switch, and what's on it."""
        rows = []
        for switch in self.network.switches_view()["switches"]:
            for port in switch.get("ports") or []:
                on = switch["on"].get(port["number"], {})
                rows.append([switch["name"], port["number"], port["up"], port.get("speed") or "", on.get("name", ""), on.get("address", ""), on.get("mac", ""), port.get("vlan") or "", port.get("errors") or 0,
                             "Guessed" if on.get("filled") else ""])
        return ["Switch", "Port", "In use", "Speed, Mb/s", "What's on it", "Address", "MAC address", "VLAN", "Errors in 24 hours", "Port known?"], rows

    def internet_list(self) -> tuple[list[str], list]:
        """Every dropout and speed test for a year, newest first."""
        now = time.time()
        gone = [(d["start"], ["Dropout", when(d["start"]), when(d["end"]), round(d["seconds"] / 60, 1), "", "", {"fine": "Fine", "gone": "Off too"}.get(d["router"], "Not known")]) for d in self.internet.dropouts(now - RANGES["year"], now)]
        speeds = [(t["ts"], ["Speed test", when(t["ts"]), "", "", t["down"], t["up"], t["problem"]]) for t in self.internet.tests(now - RANGES["year"], now)]
        return ["What", "Start", "End", "Lasted, minutes", "Down, Mb/s", "Up, Mb/s", "Your router, or what went wrong"], [row for _, row in sorted(gone + speeds, key=lambda pair: -pair[0])]

    def readings(self, device: str, label: str, span: str) -> tuple[list[str], list]:
        """The points of one graph."""
        name = self.store.devices[device].name if device in self.store.devices else device
        return ["When", f"{name}: {label}"], [[when(ts), value] for ts, value in self.history.graph(device, label, span if span in RANGES else "month")]
