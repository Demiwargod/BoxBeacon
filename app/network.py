"""
The whole network in one place: what the Switches page and the Map are made from.

What it does:
    Brings together everything Box Beacon knows about what's joined to what:
    the devices it watches, what each switch has seen on its ports
    (app/switches.py), what UniFi says, the names found by the network scan,
    and anything a person has said. app/joins.py works out the joins from that,
    and app/web_layout.py gives everything a place on the map.

    Things nobody has named are called after what they are and who made them,
    "Hikvision camera 0c:22". A machine with several network sockets, as many a
    NAS has, is one thing. Containers, and programs watched by themselves, sit
    inside the machine they run on.

    It also looks after switches that can't be asked anything: the ones added
    by hand. Box Beacon can still tell whether one is working, from the port
    it's plugged into and from what's behind it.

    Working it all out takes a moment, so the answer is kept for a few seconds
    and used again.

What uses it: app/api_network.py, and app/main.py (emails say what a failed switch took with it, and the
"Connected devices" tab on a device's page).
What it needs: the parts named in Network's first lines.
"""

from __future__ import annotations

import time

from .containers import container_id, is_container
from .device_types import address_of, area_of, on_your_network, short_name
from .joins import INTERNET, Joined, Thing, hidden_id, work_out
from .models import Check, Device, Status, natural_key
from .placing import fill_in, free_ports, ports_of_told, put_names_on
from .scan import about, made_up, maker_of, real_name, same_box, tidy_mac, without_tail
from .switch_ports import by_number
from .web_layout import lay_out

KEEP_FOR = 20             # seconds an answer is used again
LATELY = 3600             # a hardware address seen this recently is still there
SWITCHED_ON = 900         # one seen this recently is switched on
HOW = {"worked out": "Worked it out", "told": "You told us", "guess": "Best guess"}
PROGRAMS = {"app", "automation", "backup"}   # things that run on a machine, rather than being one
OUTSIDE = {"website", "connection"}
HUBS = ("gateway", "switch", "wifi")         # things made for joining others together
SMALL_THINGS, SMALL_NETWORK = ("iot", "phones"), 40  # headings whose devices are only dots on the Map, once there are more things than this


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

    def __init__(self, store, settings, book, scan, wired_to: dict[str, tuple[str, str]], classified, neighbours, fronts=dict, hosts=lambda rows: []):
        """The last four are functions from app/main.py: every device with its type, UniFi's list of what's connected now,
        the ports of its switches, and every machine with its containers."""
        self.store, self.settings, self.book, self.scan, self.wired_to = store, settings, book, scan, wired_to
        self.classified, self.neighbours, self.fronts, self.hosts = classified, neighbours, fronts, hosts
        self.names_from_makers = dict  # {hardware address: what its owner calls it in its maker's app}. app/main.py puts the real one here
        self._from_makers: dict[str, str] = {}
        self._kept: tuple[float, Joined, dict[str, Thing], dict[str, dict]] | None = None

    def changed(self) -> None:
        """Something was just added or moved: work it out afresh next time."""
        self._kept = None

    # ------------------------------------------------------------------ everything on the network
    def gather(self, now: float) -> tuple[dict[str, Thing], dict[str, dict]]:
        """Everything there is, as app/joins.py wants it, and what the pages say about each: {id: {name, address, stage...}}."""
        self._from_makers = self.names_from_makers()
        things: dict[str, Thing] = {}
        facts: dict[str, dict] = {INTERNET: {"name": "Internet", "stage": "ok", "type": "connection", "device": ""}}
        rows = [r for r in self.classified(now) if not r[0].id.endswith((":site", ":collector"))]
        gateways = [d.id for d, kind, *_ in rows if kind.type in ("firewall", "router")]
        gateway = next((i for i in gateways if i.startswith("unifi:")), gateways[0] if gateways else "")
        told = {told_id(s): s for s in self.settings.values["switches"]["told"]}
        machines: dict[str, str] = {}      # address -> the machine there, for programs watched by themselves
        programs: dict[str, list[str]] = {}  # address -> the programs watched there
        for device, kind, _, stage, _, _ in rows:
            address = host_of(device)
            if device.id.endswith(":internet"):
                facts[INTERNET].update(stage=stage, device=device.id, info=device.info)
                continue
            macs = ({tidy_mac(device.info.get("MAC")), self.scan.macs.get(address, "")} | set(map(tidy_mac, device.macs)) | set(self.book.about(device.id).get("own_macs", []))) - {""}
            # A page someone put in Websites can still be one on their own network: its address says where it is.
            page = kind.type in OUTSIDE and on_your_network(address)
            place = "gateway" if device.id == gateway else "outside" if kind.type in OUTSIDE and not page else kind.type if kind.type in ("switch", "wifi") else "device"
            size = told[device.id]["ports"] + told[device.id]["uplinks"] if device.id in told else len(self.book.ports(device.id))
            linked = (device.behind, device.behind_port) if device.behind else next((self.wired_to[k] for k in (*macs, address) if k in self.wired_to), ("", ""))
            called = told[device.id]["name"] if device.id in told else device.name  # a new name shows at once, not after its next look
            things[device.id] = Thing(device.id, called, place, macs, *linked, maker_of(min(macs, default="")), size)
            facts[device.id] = {"name": called, "tag": self.settings.values["device_types"]["short"].get(device.id, ""), "address": address, "stage": stage, "type": kind.type, "device": device.id,
                                "model": " ".join(filter(None, (device.info.get("Make"), device.info.get("Model")))), "summary": device.summary}
            if address:
                programs.setdefault(address, []).append(device.id) if page or kind.type in PROGRAMS else machines.setdefault(address, device.id)
        for one, entry in told.items():  # only just added: it counts from now, not from its first look in half a minute
            if one not in things:
                things[one] = Thing(one, entry["name"], "switch", {self.scan.macs.get(entry["host"], "")} - {""}, ports=entry["ports"] + entry["uplinks"])
                facts[one] = {"name": entry["name"], "address": entry["host"], "stage": "ok", "type": "switch", "device": "", "model": f"{entry['make']} {entry['model']}".strip()}
        self._add_containers(rows, things, facts, machines, programs)
        self._place_programs(things, facts, machines, programs)
        for connection in self.settings.values["cloud"]["connections"]:
            one = f"cloud:{connection['id']}"
            things[one] = Thing(one, connection["name"], "outside")
            facts[one] = {"name": connection["name"], "stage": "ok", "type": "cloud", "device": ""}
        self._add_the_rest(things, facts, now)
        return things, facts

    def _add_containers(self, rows: list[tuple], things: dict[str, Thing], facts: dict[str, dict], machines: dict[str, str], programs: dict[str, list[str]]) -> None:
        """Put every container inside the machine it runs on. One that's watched by its web page or a port is already there, as that."""
        for host in self.hosts(rows):
            if host["id"] not in things:
                continue
            for c in host["containers"]:
                for address in c["addresses"]:  # some have an address of their own on the network
                    machines.setdefault(address, host["id"])
                if c["checks"]:
                    for check in c["checks"]:
                        facts[check["id"]].update(model=f"In the container {c['name']}", container=c["name"])
                        things[check["id"]].on, things[check["id"]].macs = host["id"], set(c["macs"])
                    continue
                one = container_id(host["id"], c["name"])
                things[one] = Thing(one, c["name"], "container", set(c["macs"]), watched=False, on=host["id"])
                facts[one] = {"name": c["name"], "address": next(iter(c["addresses"]), ""), "stage": c["stage"], "type": "container", "device": "", "host": host["id"],
                              "model": c["image"], "summary": c["words"]}

    def _place_programs(self, things: dict[str, Thing], facts: dict[str, dict], machines: dict[str, str], programs: dict[str, list[str]]) -> None:
        """Programs watched by themselves (Home Assistant, a web page on your own network) sit on the machine at their address.

        When nothing is known at that address, one by itself stands for the
        machine. Several sit together on a machine nobody watches yet.
        """
        for address, ones in programs.items():
            host, mac = machines.get(address, ""), self.scan.macs.get(address, "")
            if not host and len(ones) > 1 and mac:
                host = f"mac:{mac}"
                self._add_unwatched(mac, address, things, facts, True)
            for one in ones:
                if host and host != one and not things[one].on:
                    things[one].on, things[one].macs = host, set()

    def _add_unwatched(self, mac: str, address: str, things: dict[str, Thing], facts: dict[str, dict], on: bool, names=()) -> str:
        """Something on the network that isn't watched, with everything that can be worked out about it. Returns its id.

        `names` is what others call it, best first. UniFi gives things without a name their hardware address, which isn't one.
        """
        called = next(filter(None, (real_name(name, mac) for name in (self._from_makers.get(mac), *names, self.scan.names.get(address)))), "")
        one, known = f"mac:{mac}", about(called, mac, address, model=self.scan.models.get(address, ""))
        things[one] = Thing(one, known["name"], "device", {mac}, *self.wired_to.get(mac, ("", "")), known["maker"], watched=False)
        facts[one] = {"name": known["name"], "address": address, "stage": "ok" if on else "offline", "type": known["suggested"], "device": "", "mac": mac, "model": known["maker"],
                      "maker": known["maker"], "real_name": known["named"]}
        return one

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
        # A made-up address that only one machine has seen is something inside that machine, such as a container, not something on the network.
        told_of = {mac for mac in self.scan.macs.values() if not made_up(mac)} if seen or here else set()
        for mac in sorted({*seen, *here, *told_of} - taken - {""})[:3000]:
            address = here.get(mac, {}).get("ip") or address_of_mac.get(mac, "")
            on = mac in here or now - seen.get(mac, 0) < SWITCHED_ON
            one = self._add_unwatched(mac, address, things, facts, on, (here.get(mac, {}).get("name"), said.get(mac)))
            if facts[one]["type"] == "storage" and (first := self._same_box(one, mac, things, facts)):
                things[first].macs.add(mac)
                del things[one], facts[one]

    @staticmethod
    def _same_box(one: str, mac: str, things: dict[str, Thing], facts: dict[str, dict]) -> str:
        """The NAS that this is another socket of, or "". It has the same name, or a hardware address just before or after."""
        for other, thing in things.items():
            if other == one or facts.get(other, {}).get("type") != "storage":
                continue
            named = facts[one]["real_name"] and without_tail(facts[one]["name"], mac).casefold() == without_tail(facts[other]["name"], min(thing.macs, default="")).casefold()
            if named or any(same_box(own, mac) for own in thing.macs):
                return other
        return ""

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

    def unwatched_now(self, now: float | None = None) -> list[dict]:
        """Everything on the network now that isn't watched, and what each is connected to in words, for app/arrivals.py."""
        joined, _, facts = self.picture(now)
        here = []
        for one, fact in facts.items():
            if one.startswith("mac:") and (fact["stage"] == "ok" or fact["address"] in self.scan.answered):
                place = self.where(one, joined, facts)
                at = f"port {place['port']} of {place['to_name']}" if place["port"] and place["link"] != "wifi" else place["to_name"]
                here.append({"mac": fact["mac"], "address": fact["address"], "name": fact["name"], "named": fact["real_name"], "maker": fact["maker"], "type": fact["type"],
                             "where": at if place["to"] != INTERNET else ""})
        return here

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

    def port_label(self, switch_id: str, port: str) -> str:
        """What somebody called a port, on the switch itself."""
        return next((p.name for p in self.book.ports(switch_id) if p.number == port), "")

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
            if len(ones) > 1:
                out[port] = {"id": "", "name": f"{len(ones)} devices", "tag": str(len(ones)), "address": "", "behind": 0, "names": [facts[i]["name"] for i in ones][:12], "stage": "ok"}
            else:
                out[port] = self._on_port(ones[0], joined, facts, bool(own) and ones[0] == own.to)
        return out

    def _on_port(self, one: str, joined: Joined, facts: dict, way_out: bool = False) -> dict:
        """What to say about one thing that's plugged into a switch. `way_out` is what the switch itself is plugged into."""
        fact, join = facts.get(one, {}), joined.joins.get(one)
        under = [i for i in joined.inside().get(one, []) if not is_container(i)]
        return {"id": one, "name": fact.get("name", ""), "tag": fact.get("tag") or cable_tag(fact.get("name", "")), "address": fact.get("address", ""),
                "mac": fact.get("mac") or next(iter(sorted(self._macs(one))), ""), "behind": 0 if way_out else len(self.devices_behind(one, joined)), "names": [facts[i]["name"] for i in under if i in facts][:12],
                "device": fact.get("device", ""), "model": fact.get("model", ""), "stage": fact.get("stage", "ok"), "type": fact.get("type", ""),
                "how": join.how if join else "", "way_out": way_out, "link": join.link if join else ""}

    def _place(self, one: str, row: dict, joined: Joined, facts: dict) -> None:
        """Put everything on a switch into a port: where it's known to be, or else in the next free one. See app/placing.py."""
        told, own, switches = row["kind"] == "told", joined.joins.get(one), self.settings.values["switches"]
        numbers, on = {p["number"] for p in row["ports"]}, row["on"]
        for port in set(on) - numbers:  # someone gave a port it hasn't got, or it used to have more
            del on[port]
        loose = [self._on_port(i, joined, facts) for i in joined.inside().get(one, []) if joined.joins[i].port not in numbers and joined.joins[i].link != "inside" and i in facts]
        last = None
        if told and own and not own.own_port:
            place = switches["way_out"].get(one, "")
            up = self._on_port(own.to, joined, facts, True)
            if place in numbers and place not in on:
                on[place] = {**up, "how": "told"}
            else:
                last = up
        loose += put_names_on(on, [n for n in switches["named"] if n["on"] == one], numbers, cable_tag)
        row["spare"] = fill_in(on, loose, free_ports(row["ports"], on, told), last)
        for port in row["ports"]:
            if told:
                port["up"] = port["number"] in on

    @staticmethod
    def devices_behind(one: str, joined: Joined) -> list[str]:
        """Everything that would go if this did. Containers go with their machine, but they aren't devices, so they aren't counted."""
        return [i for i in joined.behind(one) if not is_container(i)]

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
            fact, said = facts[one], self.book.about(one)
            row = {"id": one, "name": fact["name"], "stage": fact["stage"], "summary": fact.get("summary", ""), "address": fact.get("address", ""), "model": fact.get("model", ""),
                   "kind": "told" if one in told else "asked" if said else "unifi", "where": self.where(one, joined, facts), "behind": len(self.devices_behind(one, joined))}
            if said:
                live = self.book.live.get(one, {})
                row.update(version=said.get("version", ""), has_list=said.get("has_list", False), ports=self.book.port_rows(one, now), on=self.on_ports(one, joined, facts),
                           up_for=live.get("up_for"), at=live.get("at"), gauges={g.label: g.value for g in self.store.devices[one].gauges} if one in self.store.devices else {})
            elif one in fronts:  # UniFi looks after this one, and says which ports are in use
                blank = {"unit": 1, "vlan": 0, "tagged": [], "called": "", "errors": 0, "bad": False, "since": None, "down": None, "back": None}
                ports = {p["number"] for p in fronts[one]}
                loose = any(joined.joins[i].port not in ports and i in facts for i in joined.inside().get(one, []))
                row.update(version=self.store.devices[one].info.get("Firmware", "") if one in self.store.devices else "", has_list=not loose, ports=[{**blank, **p} for p in fronts[one]],
                           on=self.on_ports(one, joined, facts), up_for=None, at=None, gauges={g.label: g.value for g in self.store.devices[one].gauges} if one in self.store.devices else {})
            if one in told:
                row["told"] = told[one]
                row.update(version="", has_list=True, ports=ports_of_told(told[one]["ports"], told[one]["uplinks"]), on=self.on_ports(one, joined, facts), up_for=None, at=None, gauges={})
            if row.get("ports"):
                self._place(one, row, joined, facts)
            rows.append(row)
        rows.sort(key=lambda r: (r["id"] != joined.centre, r["kind"] != "asked", -len(r.get("ports", [])), r["name"].casefold()))
        hidden = [{"id": one, "where": self.where(one, joined, facts), "behind": len(self.devices_behind(one, joined)),
                   "names": [facts[i]["name"] for i in self.devices_behind(one, joined) if i in facts][:12]} for one in joined.hidden]
        return {"switches": rows, "hidden": hidden, "names_from": self._names_from(), "known": self._names(things, facts)}

    @staticmethod
    def _names(things: dict[str, Thing], facts: dict[str, dict]) -> list[str]:
        """The names a person could choose from when they say what's in a port: everything watched, and whatever has a name of its own."""
        named = {facts[t.id]["name"] for t in things.values() if t.kind in ("device", "switch", "wifi", "gateway") and (t.watched or facts[t.id].get("real_name"))}
        return sorted(named, key=natural_key)[:500]

    def called(self, name: str) -> str:
        """The id of the one thing with this name, or "" when there isn't one or there are several."""
        _, things, facts = self.picture()
        same = [i for i in things if facts[i]["name"].casefold() == name.casefold() and things[i].kind not in ("outside", "container")]
        return same[0] if len(same) == 1 else ""

    def _names_from(self) -> str:
        """Where the names on the page come from, in words."""
        sources = (["UniFi"] if self.settings.values["unifi"]["url"] or self.neighbours() else []) + (["the network scan"] if self.scan.last_scan else []) + ["your agents"]
        return " and ".join(sources[:2])

    # ------------------------------------------------------------------ the tabs on a device's page
    @staticmethod
    def joined_to(one: str, joined: Joined, facts: dict, under: dict[str, list[str]]) -> tuple[list[tuple[str, str, bool]], list[tuple[str, str, bool]]]:
        """What's connected to something, and what runs on it, each as (its id, the port here, whether there's a switch in between that nobody can see).

        `under` is joined.inside(). Containers have a tab of their own, and so does anything watched inside one.
        """
        connected, running = [], []
        for member in under.get(one, []):
            if member in joined.hidden:  # it has no page of its own, so what's on it is listed here
                connected += [(other, joined.hidden[member][1], True) for other in under.get(member, [])]
            elif joined.joins[member].link != "inside":
                connected.append((member, joined.joins[member].port, False))
            elif not is_container(member) and not facts.get(member, {}).get("container"):
                running.append((member, "", False))
        return connected, running

    def tab_counts(self, now: float | None = None) -> dict[str, dict]:
        """The numbers on each watched device's tabs, {"connected": 23, "running": None}. None means there's no such tab.

        A switch, an access point or a gateway has the first one even when nothing's connected.
        """
        joined, things, facts = self.picture(now)
        under, out = joined.inside(), {}
        for one, thing in things.items():
            if thing.watched and (thing.kind in HUBS or one in under):
                connected, running = self.joined_to(one, joined, facts, under)
                out[one] = {"connected": len(connected) if connected or thing.kind in HUBS else None, "running": len(running) or None}
        return out

    def connected_view(self, one: str, now: float | None = None) -> dict:
        """What's connected to one device or runs on it, by port and then by name, and what it's connected to itself."""
        joined, things, facts = self.picture(now)
        lamps, (connected, running) = self.book.live.get(one, {}).get("ports", {}), self.joined_to(one, joined, facts, joined.inside())
        return {"rows": self._rows(connected, lamps, joined, things, facts), "running": self._rows(running, lamps, joined, things, facts),
                "where": self.where(one, joined, facts), "kind": things[one].kind if one in things else ""}

    def _rows(self, members: list[tuple[str, str, bool]], lamps: dict, joined: Joined, things: dict[str, Thing], facts: dict[str, dict]) -> list[dict]:
        """A line for each of these, for the lists on a device's page. `lamps` is how each port is now."""
        rows = []
        for member, port, unseen in members:
            fact, join = facts.get(member, {}), joined.joins[member]
            mac = fact.get("mac") or min(things[member].macs, default="") if member in things else ""
            rows.append({"id": member, "name": fact.get("name", ""), "address": fact.get("address", ""), "mac": mac, "maker": fact.get("maker") or maker_of(mac), "type": fact.get("type", ""),
                         "stage": fact.get("stage", "ok"), "device": fact.get("device", ""), "port": port, "link": join.link, "how": join.how, "unseen": unseen,
                         "behind": len(self.devices_behind(member, joined)), "speed": lamps.get(port, {}).get("speed") or 0})
        return sorted(rows, key=lambda row: (by_number(row["port"]), natural_key(row["name"])))

    def place_of(self, one: str) -> dict:
        """What something is plugged into, and how many things are behind it, for the box that explains an event."""
        joined, things, facts = self.picture()
        place = self.where(one, joined, facts)
        return {**place, "to_name": place["to_name"] if place["to"] != INTERNET else "", "hub": one in things and things[one].kind in HUBS, "behind": len(self.devices_behind(one, joined))}

    # ------------------------------------------------------------------ the Map
    def map_view(self, narrow: bool = False, now: float | None = None) -> dict:
        """The map, ready to draw, and what to say about each thing on it."""
        joined, things, facts = self.picture(now)
        hubs = {t.id for t in things.values() if t.kind in HUBS} | set(joined.hidden) | {INTERNET}
        # On a big network, dozens of smart plugs with their names on would hide everything else, so they're dots like the phones.
        plain = SMALL_THINGS if len(things) > SMALL_NETWORK else ()
        watched = {t.id for t in things.values() if t.watched and area_of(facts[t.id]["type"]) not in plain}
        named = watched | {one for one, fact in facts.items() if fact.get("real_name")}
        order = {one: (one not in watched, by_number(joined.joins[one].port) if one in joined.joins else (), facts[one]["name"].casefold()) if one in things else (False, (), "")
                 for one in facts}
        drawn = lay_out(joined, {one: fact["name"] for one, fact in facts.items()}, hubs, order, named, watched, narrow)
        inside = joined.inside()
        told = {}
        for one in {s["id"] for s in drawn["spots"]} | set(joined.unplaced):
            fact, join, thing = facts.get(one, {}), joined.joins.get(one), things.get(one)
            behind = self.devices_behind(one, joined)
            speed = self.book.live.get(join.to, {}).get("ports", {}).get(join.port, {}) if join else {}
            own = self.book.live.get(one, {}).get("ports", {}).get(join.own_port, {}) if join else {}
            direct = inside.get(one, [])
            told[one] = {"name": fact.get("name", ""), "mac": fact.get("mac") or (min(thing.macs, default="") if thing else ""), "maker": fact.get("maker", ""), "host": fact.get("host", ""), "model": fact.get("model", ""), "address": fact.get("address", ""), "stage": fact.get("stage", "ok"), "type": fact.get("type", ""),
                          "kind": thing.kind if thing else "hidden" if one in joined.hidden else "internet", "device": fact.get("device", ""), "summary": fact.get("summary", ""),
                          "asked": bool(self.book.about(one)) or one.startswith("unifi:") or one == INTERNET, "where": self.where(one, joined, facts), "speed": speed.get("speed") or own.get("speed") or 0,
                          "behind": len(behind), "under": [[facts[i]["name"], i] for i in sorted(direct, key=lambda i: order.get(i, (True, (), "")))[:40] if i in facts], "more": max(0, len(direct) - 40)}
        questions = [{**q, "switch_name": facts.get(q["switch"], {}).get("name", ""), "name": facts.get(q["id"], {}).get("name", ""), "to_name": facts.get(q.get("to"), {}).get("name", "")}
                     for q in joined.ask if q["switch"] in facts]
        return {**drawn, "about": told, "ask": questions, "unplaced": joined.unplaced, "centre": joined.centre, "count": sum(one in things and not is_container(one) for one in joined.joins),
                "containers": sum(map(is_container, joined.joins)),
                "places": [{"id": t.id, "name": t.name, "kind": t.kind, "ports": t.ports} for t in things.values() if t.kind in HUBS or (t.watched and inside.get(t.id))]}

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
