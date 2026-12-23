"""
The whole network in one place: what the Switches page and the Map are made from.

What it does:
    Brings together everything Box Beacon knows about what's joined to what:
    the devices it watches, what each switch has seen on its ports
    (app/switches.py), what UniFi says, the names found by the network scan,
    and anything a person has said. app/joins.py works out the joins from that,
    and app/web_layout.py gives everything a place on the map.

    It also looks after switches that can't be asked anything: the ones added
    by hand. Box Beacon can still tell whether one is working, from the port
    it's plugged into and from what's behind it.

    Working it all out takes a moment, so the answer is kept for a few seconds
    and used again.

What uses it: app/api_network.py, and app/main.py (emails say what a failed switch took with it).
What it needs: the parts named in Network's first lines.
"""

from __future__ import annotations

import time

from .device_types import address_of, short_name
from .joins import INTERNET, Joined, Thing, hidden_id, work_out
from .models import Check, Device, Status
from .scan import KINDS, guess, maker_of, tidy_mac
from .switch_ports import by_number
from .web_layout import lay_out

KEEP_FOR = 20             # seconds an answer is used again
LATELY = 3600             # a hardware address seen this recently is still there
SWITCHED_ON = 900         # one seen this recently is switched on
HOW = {"worked out": "Worked it out", "told": "You told us", "guess": "Best guess"}
PROGRAMS = {"app", "automation", "backup"}   # things that run on a machine, rather than being one
OUTSIDE = {"website", "connection"}


def host_of(device: Device) -> str:
    """A device's address on its own, without a web address's extras. "" for an address that only means "this machine"."""
    host = address_of(device).split("/")[0]
    host = host.rsplit(":", 1)[0] if host.count(":") <= 1 else ""
    return "" if host.startswith("127.") or host == "localhost" else host


def cable_tag(name: str) -> str:
    """Up to 8 characters for the label on a cable: "Lounge" stays whole, "Office printer" becomes "OFFICE P" and "GS1200-8HPv3" "8HPV3"."""
    text = " ".join(name.replace("_", " ").split()).upper()
    if len(text) <= 8:
        return text or "?"
    first, *rest = text.split(" ")
    if not rest:
        _, _, tail = first.partition("-")
        return tail if 2 < len(tail) <= 8 else first[:8]
    if " " in short_name(name):  # it kept a word people know, such as PC or TV: "Main office PC" is "MO PC"
        return short_name(name)
    letters = "".join(word if word.isdigit() else word[0] for word in rest if word[0].isalnum())
    return f"{first} {letters}" if len(first) + 1 + len(letters) <= 8 else short_name(name) if len(short_name(name)) > 2 else f"{first[:max(1, 7 - len(letters))]} {letters}"[:8]


def told_id(entry: dict) -> str:
    """The device id of a switch added by hand."""
    return f"told:{entry['id']}"


class Network:
    """What's on the network and how it's joined up."""

    def __init__(self, store, settings, book, scan, wired_to: dict[str, tuple[str, str]], classified, neighbours, fronts=dict):
        """The last three are functions from app/main.py: every device with its type, UniFi's list of what's connected now, and the ports of its switches."""
        self.store, self.settings, self.book, self.scan, self.wired_to = store, settings, book, scan, wired_to
        self.classified, self.neighbours, self.fronts = classified, neighbours, fronts
        self._kept: tuple[float, Joined, dict[str, Thing], dict[str, dict]] | None = None

    def changed(self) -> None:
        """Something was just added or moved: work it out afresh next time."""
        self._kept = None

    # ------------------------------------------------------------------ everything on the network
    def gather(self, now: float) -> tuple[dict[str, Thing], dict[str, dict]]:
        """Everything there is, as app/joins.py wants it, and what the pages say about each: {id: {name, address, stage...}}."""
        things: dict[str, Thing] = {}
        facts: dict[str, dict] = {INTERNET: {"name": "Internet", "stage": "ok", "type": "connection", "device": ""}}
        rows = [r for r in self.classified(now) if not r[0].id.endswith((":site", ":collector"))]
        gateways = [d.id for d, kind, *_ in rows if kind.type in ("firewall", "router")]
        gateway = next((i for i in gateways if i.startswith("unifi:")), gateways[0] if gateways else "")
        told = {told_id(s): s for s in self.settings.values["switches"]["told"]}
        machines: dict[str, str] = {}      # address -> the machine there, for programs watched by themselves
        for device, kind, _, stage, _, _ in rows:
            address = host_of(device)
            if device.id.endswith(":internet"):
                facts[INTERNET].update(stage=stage, device=device.id, info=device.info)
                continue
            macs = {tidy_mac(device.info.get("MAC")), self.scan.macs.get(address, "")} | set(self.book.about(device.id).get("own_macs", []))
            place = "gateway" if device.id == gateway else "outside" if kind.type in OUTSIDE else kind.type if kind.type in ("switch", "wifi") else "device"
            size = told[device.id]["ports"] + told[device.id]["uplinks"] if device.id in told else len(self.book.ports(device.id))
            linked = (device.behind, device.behind_port) if device.behind else next((self.wired_to[k] for k in (*macs, address) if k in self.wired_to), ("", ""))
            called = told[device.id]["name"] if device.id in told else device.name  # a new name shows at once, not after its next look
            things[device.id] = Thing(device.id, called, place, macs - {""}, *linked, maker_of(next(iter(macs - {""}), "")), size)
            facts[device.id] = {"name": called, "tag": self.settings.values["device_types"]["short"].get(device.id, ""), "address": address, "stage": stage, "type": kind.type, "device": device.id,
                                "model": " ".join(filter(None, (device.info.get("Make"), device.info.get("Model")))), "summary": device.summary}
            if address and kind.type not in PROGRAMS:
                machines.setdefault(address, device.id)
        for one, entry in told.items():  # only just added: it counts from now, not from its first look in half a minute
            if one not in things:
                things[one] = Thing(one, entry["name"], "switch", {self.scan.macs.get(entry["host"], "")} - {""}, ports=entry["ports"] + entry["uplinks"])
                facts[one] = {"name": entry["name"], "address": entry["host"], "stage": "ok", "type": "switch", "device": "", "model": f"{entry['make']} {entry['model']}".strip()}
        for one, thing in things.items():  # Home Assistant on the same Pi as an agent, say: one machine, two devices
            host = machines.get(facts[one].get("address", ""))
            if facts[one]["type"] in PROGRAMS and host and host != one:
                thing.on, thing.macs = host, set()
        for connection in self.settings.values["cloud"]["connections"]:
            one = f"cloud:{connection['id']}"
            things[one] = Thing(one, connection["name"], "outside")
            facts[one] = {"name": connection["name"], "stage": "ok", "type": "cloud", "device": ""}
        self._add_the_rest(things, facts, now)
        return things, facts

    def _add_the_rest(self, things: dict[str, Thing], facts: dict[str, dict], now: float) -> None:
        """Everything else a switch, UniFi or an agent has seen: not watched, but still plugged in somewhere."""
        taken = {mac for thing in things.values() for mac in thing.macs}
        address_of_mac = {mac: address for address, mac in self.scan.macs.items()}
        here = {tidy_mac(n.get("mac")): n for n in self.neighbours()}
        seen, said = {}, {}
        for switch_id in self.book.known:
            for mac, (_, at) in self.book.seen_with_times(switch_id).items():
                seen[mac] = max(at, seen.get(mac, 0))
            said.update(self.book.about(switch_id).get("next_to", {}))
        for mac in sorted({*seen, *here, *(self.scan.macs.values() if seen or here else ())} - taken - {""})[:3000]:
            address = here.get(mac, {}).get("ip") or address_of_mac.get(mac, "")
            maker = maker_of(mac)
            name = here.get(mac, {}).get("name") or self.scan.names.get(address) or said.get(mac) or (f"{maker} device" if maker else "Not named")
            one = f"mac:{mac}"
            things[one] = Thing(one, name, "device", {mac}, *self.wired_to.get(mac, ("", "")), maker, watched=False)
            on = mac in here or now - seen.get(mac, 0) < SWITCHED_ON
            facts[one] = {"name": name, "address": address, "stage": "ok" if on else "offline", "type": KINDS[guess(name, mac, set())][1], "device": "", "mac": mac, "model": maker,
                          "real_name": not name.endswith(" device") and name != "Not named"}

    def picture(self, now: float | None = None) -> tuple[Joined, dict[str, Thing], dict[str, dict]]:
        """How everything is joined, everything there is, and what to say about each."""
        now = now or time.time()
        if self._kept is None or now - self._kept[0] > KEEP_FOR:
            things, facts = self.gather(now)
            seen = {}
            for switch_id in set(self.book.known) & set(things):
                rows = self.book.seen_with_times(switch_id)
                newest = max((at for _, at in rows.values()), default=0)
                seen[switch_id] = {mac: (port, newest - at < LATELY) for mac, (port, at) in rows.items()}
            behind = self.settings.values["behind"]
            joined = work_out(list(things.values()), seen, behind["set"], behind["ports"], set(self.settings.values["switches"]["not_switches"]))
            for hidden, (switch_id, port) in joined.hidden.items():
                facts[hidden] = {"name": "A switch?", "stage": "guess", "type": "switch", "device": "", "tag": "?", "model": "Can't be seen"}
            self._kept = (now, joined, things, facts)
        return self._kept[1:]

    # ------------------------------------------------------------------ for the emails and the device page
    def connected_through(self, device_id: str) -> str:
        """The nearest watched device this one is connected through, or ""."""
        joined, _, facts = self.picture()
        at, steps = joined.joins.get(device_id), 0
        while at and steps < 50:
            device = facts.get(at.to, {}).get("device")
            if device and device in self.store.devices:
                return device if device != device_id else ""
            at, steps = joined.joins.get(at.to), steps + 1
        return ""

    def found_link(self, device_id: str) -> str:
        """The same, but only when Box Beacon worked it out: "" if a person chose it."""
        join = self.picture()[0].joins.get(device_id)
        return self.connected_through(device_id) if join and join.how != "told" else ""

    # ------------------------------------------------------------------ switches that can't be asked
    def told_devices(self, answers: dict[str, bool]) -> list[Device]:
        """The switches added by hand, as devices. `answers` says which of those with an address answered just now."""
        joined, _, facts = self.picture()
        out = []
        for entry in self.settings.values["switches"]["told"]:
            one = told_id(entry)
            info = {"Make": entry["make"], "Model": entry["model"], "IP": entry["host"],
                    "Ports": f"{entry['ports']} at {speed_words(entry['speed'])}" + (f", {entry['uplinks']} at {speed_words(entry['uplink_speed'])}" if entry["uplinks"] else "")}
            out.append(Device(id=one, name=entry["name"], category="network", source="told:switches", checks=[self._told_check(one, entry, answers, joined, facts)],
                              info={k: v for k, v in info.items() if v}))
        return out

    def _told_check(self, one: str, entry: dict, answers: dict[str, bool], joined: Joined, facts: dict) -> Check:
        """Whether a switch that can't be asked is working, from whatever can be seen of it."""
        if entry["host"]:
            return Check("Connection", Status.OK, "Answering") if answers.get(one) else Check("Connection", Status.CRIT, "Not answering")
        join = joined.joins.get(one)
        port = self.book.live.get(join.to, {}).get("ports", {}).get(join.port) if join else None
        if port:
            name = facts.get(join.to, {}).get("name", "")
            return Check("Connection", Status.OK, f"Port {join.port} of {name} is connected") if port["up"] else \
                Check("Connection", Status.CRIT, f"Port {join.port} of {name} has nothing on it: it's off or unplugged")
        behind = [facts[i] for i in joined.behind(one) if facts.get(i, {}).get("device")]
        always_on = [f for f in behind if f["stage"] != "offline"]
        if len(always_on) >= 2 and all(f["stage"] == "down" for f in always_on):
            return Check("Connection", Status.CRIT, "Everything behind it has stopped answering")
        return Check("Connection", Status.OK, "Can't be asked, but what's behind it is fine" if behind else "Can't be asked")

    # ------------------------------------------------------------------ the Switches page
    def where(self, one: str, joined: Joined, facts: dict) -> dict:
        """What something is plugged into, for the pages."""
        join = joined.joins.get(one)
        if not join:
            return {"to": "", "to_name": "", "port": "", "how": "", "link": ""}
        return {"to": join.to, "to_name": facts.get(join.to, {}).get("name", ""), "port": join.port, "own_port": join.own_port, "how": join.how, "link": join.link}

    def on_ports(self, switch_id: str, joined: Joined, facts: dict) -> dict[str, dict]:
        """What's on each port of a switch: its name and address, or how many things are there."""
        found: dict[str, list[str]] = {}
        for one, join in joined.joins.items():
            if join.to == switch_id and join.port:
                found.setdefault(join.port, []).append(one)
        own = joined.joins.get(switch_id)
        if own and own.own_port:
            found.setdefault(own.own_port, []).insert(0, own.to)
        out = {}
        for port, ones in found.items():
            first, behind = ones[0], 0 if own and ones[0] == own.to else len(joined.behind(ones[0]))
            fact = facts.get(first, {})
            if len(ones) > 1:
                out[port] = {"id": "", "name": f"{len(ones)} devices", "tag": str(len(ones)), "address": "", "behind": 0, "names": [facts[i]["name"] for i in ones][:12], "stage": "ok"}
                continue
            under = joined.inside().get(first, [])
            out[port] = {"id": first, "name": fact.get("name", ""), "tag": fact.get("tag") or cable_tag(fact.get("name", "")), "address": fact.get("address", ""),
                         "mac": fact.get("mac") or next(iter(sorted(self._macs(first))), ""), "behind": behind, "names": [facts[i]["name"] for i in under if i in facts][:12],
                         "device": fact.get("device", ""), "model": fact.get("model", ""), "stage": fact.get("stage", "ok"), "type": fact.get("type", ""),
                         "how": joined.joins[first].how if first in joined.joins else "", "way_out": bool(own and first == own.to), "link": joined.joins[first].link if first in joined.joins else ""}
        return out

    def _macs(self, one: str) -> set[str]:
        """The hardware addresses of something."""
        thing = self.picture()[1].get(one)
        return thing.macs if thing else set()

    def switches_view(self, now: float | None = None) -> dict:
        """Everything on the Switches page."""
        now = now or time.time()
        joined, things, facts = self.picture(now)
        told, fronts = {told_id(s): s for s in self.settings.values["switches"]["told"]}, self.fronts()
        rows = []
        for one, thing in things.items():
            if thing.kind != "switch":
                continue
            fact, about = facts[one], self.book.about(one)
            row = {"id": one, "name": fact["name"], "stage": fact["stage"], "summary": fact.get("summary", ""), "address": fact.get("address", ""), "model": fact.get("model", ""),
                   "kind": "told" if one in told else "asked" if about else "unifi", "where": self.where(one, joined, facts), "behind": len(joined.behind(one))}
            if about:
                live = self.book.live.get(one, {})
                row.update(version=about.get("version", ""), has_list=about.get("has_list", False), ports=self.book.port_rows(one, now), on=self.on_ports(one, joined, facts),
                           up_for=live.get("up_for"), at=live.get("at"), gauges={g.label: g.value for g in self.store.devices[one].gauges} if one in self.store.devices else {})
            elif one in fronts:  # UniFi looks after this one, and says which ports are in use
                blank = {"unit": 1, "vlan": 0, "tagged": [], "called": "", "errors": 0, "bad": False, "since": None, "down": None, "back": None}
                ports = {p["number"] for p in fronts[one]}
                loose = [facts[i]["name"] for i in joined.inside().get(one, []) if joined.joins[i].port not in ports and i in facts]
                row.update(version=self.store.devices[one].info.get("Firmware", "") if one in self.store.devices else "", has_list=not loose, loose=sorted(loose)[:60], ports=[{**blank, **p} for p in fronts[one]],
                           on=self.on_ports(one, joined, facts), up_for=None, at=None, gauges={g.label: g.value for g in self.store.devices[one].gauges} if one in self.store.devices else {})
            if one in told:
                row["told"] = told[one]
            rows.append(row)
        rows.sort(key=lambda r: (r["id"] != joined.centre, r["kind"] != "asked", -len(r.get("ports", [])), r["name"].casefold()))
        hidden = [{"id": one, "where": self.where(one, joined, facts), "behind": len(joined.behind(one)), "names": [facts[i]["name"] for i in joined.behind(one) if i in facts][:12]}
                  for one in joined.hidden]
        return {"switches": rows, "hidden": hidden, "names_from": self._names_from()}

    def _names_from(self) -> str:
        """Where the names on the page come from, in words."""
        sources = (["UniFi"] if self.settings.values["unifi"]["url"] or self.neighbours() else []) + (["the network scan"] if self.scan.last_scan else []) + ["your agents"]
        return " and ".join(sources[:2])

    # ------------------------------------------------------------------ the Map
    def map_view(self, narrow: bool = False, now: float | None = None) -> dict:
        """The map, ready to draw, and what to say about each thing on it."""
        joined, things, facts = self.picture(now)
        order = {one: (not things[one].watched, by_number(joined.joins[one].port) if one in joined.joins else (), facts[one]["name"].casefold()) if one in things else (False, (), "")
                 for one in facts}
        hubs = {t.id for t in things.values() if t.kind in ("gateway", "switch", "wifi")} | set(joined.hidden) | {INTERNET}
        named = {t.id for t in things.values() if t.watched or facts[t.id].get("real_name")}
        drawn = lay_out(joined, {one: fact["name"] for one, fact in facts.items()}, hubs, order, named, narrow)
        inside = joined.inside()
        about = {}
        for one in {s["id"] for s in drawn["spots"]} | set(joined.unplaced):
            fact, join, thing = facts.get(one, {}), joined.joins.get(one), things.get(one)
            behind = joined.behind(one)
            speed = self.book.live.get(join.to, {}).get("ports", {}).get(join.port, {}) if join else {}
            own = self.book.live.get(one, {}).get("ports", {}).get(join.own_port, {}) if join else {}
            direct = inside.get(one, [])
            about[one] = {"name": fact.get("name", ""), "model": fact.get("model", ""), "address": fact.get("address", ""), "stage": fact.get("stage", "ok"), "type": fact.get("type", ""),
                          "kind": thing.kind if thing else "hidden" if one in joined.hidden else "internet", "device": fact.get("device", ""), "summary": fact.get("summary", ""),
                          "asked": bool(self.book.about(one)) or one.startswith("unifi:") or one == INTERNET, "where": self.where(one, joined, facts), "speed": speed.get("speed") or own.get("speed") or 0,
                          "behind": len(behind), "under": [[facts[i]["name"], i] for i in sorted(direct, key=lambda i: order.get(i, (True, (), "")))[:40] if i in facts], "more": max(0, len(direct) - 40)}
        questions = [{**q, "switch_name": facts.get(q["switch"], {}).get("name", ""), "name": facts.get(q["id"], {}).get("name", ""), "to_name": facts.get(q.get("to"), {}).get("name", "")}
                     for q in joined.ask if q["switch"] in facts]
        return {**drawn, "about": about, "ask": questions, "unplaced": joined.unplaced, "centre": joined.centre, "count": sum(one in things for one in joined.joins),
                "places": [{"id": t.id, "name": t.name, "kind": t.kind, "ports": t.ports} for t in things.values() if t.kind in ("switch", "wifi", "gateway") or (t.watched and inside.get(t.id))]}

    def to_check(self) -> int:
        """How many joins a person could settle, for the number beside Map in the menu."""
        return len(self.picture()[0].ask)

    def hidden_behind(self, switch_id: str, port: str) -> list[str]:
        """The names of what's on a port, for "these go under it by themselves" when adding a switch there."""
        joined, _, facts = self.picture()
        ones = [one for one, join in joined.joins.items() if join.to == switch_id and join.port == port]
        hidden = hidden_id(switch_id, port)
        ones = [i for one in ones for i in (joined.inside().get(one, []) if one == hidden else [one])]
        return [facts[i]["name"] for i in ones if i in facts]


def speed_words(megabits: int) -> str:
    """A speed the way it's written on a box: 100 Mb, 1 Gb, 2.5 Gb."""
    return f"{megabits / 1000:g} Gb" if megabits >= 1000 else f"{megabits} Mb"
