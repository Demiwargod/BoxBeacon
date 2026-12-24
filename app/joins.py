"""
What's plugged into what, worked out from what the switches and UniFi say.

What it does:
    Every switch keeps a list of the hardware addresses it has seen on each of
    its ports. Put the lists of all the switches together and you can work out
    how everything is joined up:

      * a switch sees everything on the network, but most of it through one
        port: the one that leads to the way out (the gateway). Whatever it sees
        on its other ports is on its far side;
      * if two switches both see a printer on their far side, the printer is on
        the one that is itself on the far side of the other;
      * several devices on one port means there's another switch in between.
        If you've added one there, they go under it. If not, Box Beacon asks.

    UniFi says which access point each phone is on, and what its own switches
    see. Whatever a person says always wins.

    Every join says how it's known: "worked out", "told" (a person said so) or
    "guess". Nothing here asks the network anything, so it's quick to work out
    again whenever something changes.

What uses it: app/api_network.py (the Map and Switches pages) and app/main.py (one alert for a failed switch, not twenty).
What it needs: nothing but Python, and app/scan.py for knowing a made-up hardware address.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .scan import made_up

INTERNET = "internet"
DESK_PHONES = {"Yealink", "Poly", "Grandstream", "Snom"}  # these have a second socket, for the PC on the same desk
VIRTUAL = ("00:0c:29", "00:50:56", "00:05:69", "00:15:5d", "00:16:3e", "08:00:27")  # VMware, Hyper-V, Xen and VirtualBox


@dataclass
class Thing:
    """Anything that can be on the map."""

    id: str
    name: str
    kind: str = "device"                          # "gateway", "switch", "wifi" (an access point), "outside" (a website or cloud), "container" or "device"
    macs: set[str] = field(default_factory=set)
    behind: str = ""                              # what UniFi says it's connected to
    behind_port: str = ""                         # and the port there, if it says
    maker: str = ""
    ports: int = 0                                # how many it has, for a switch
    watched: bool = True
    on: str = ""                                  # the machine it runs on, for a container or a program watched by itself


@dataclass
class Join:
    """How one thing is joined to the next one in."""

    to: str
    port: str = ""                                # the port on that one
    own_port: str = ""                            # the port on this one, when this is a switch
    how: str = "worked out"                       # or "told" or "guess"
    link: str = "cable"                           # or "wifi", or "inside" for a virtual machine, a container or a program


@dataclass
class Joined:
    """The whole picture."""

    joins: dict[str, Join] = field(default_factory=dict)
    hidden: dict[str, tuple[str, str]] = field(default_factory=dict)  # the id of a switch nobody can see -> (the switch it's on, the port)
    ask: list[dict] = field(default_factory=list)                     # what a person could settle
    centre: str = ""
    unplaced: list[str] = field(default_factory=list)

    def inside(self) -> dict[str, list[str]]:
        """Each thing -> everything joined straight to it."""
        under = defaultdict(list)
        for one, join in self.joins.items():
            under[join.to].append(one)
        return under

    def behind(self, thing_id: str) -> list[str]:
        """Everything that would go if this did."""
        under, found, look = self.inside(), {}, [thing_id]
        while look:
            for one in under.get(look.pop(), []):
                if one not in found:
                    found[one] = True
                    look.append(one)
        return list(found)


def hidden_id(switch_id: str, port: str) -> str:
    """The id of a switch that can't be seen, from where it is."""
    return f"hidden:{switch_id}|{port}"


class _Working:
    """The working out, a step at a time."""

    def __init__(self, things: dict[str, Thing], seen: dict[str, dict[str, tuple[str, bool]]], chosen: dict[str, str], ports: dict[str, str], fine: set[str]):
        """See work_out() for what each of these is."""
        self.things, self.chosen, self.ports, self.fine, self.out = things, chosen, ports, fine, Joined()
        self.owner = {mac: thing.id for thing in things.values() for mac in thing.macs}
        self.gateway = next((t.id for t in things.values() if t.kind == "gateway"), "")
        # What each switch sees, by thing: {switch: {thing: (port, seen lately)}}. UniFi's own switches and gateway don't say which port.
        self.sees: dict[str, dict[str, tuple[str, bool]]] = defaultdict(dict)
        for thing in things.values():
            if thing.behind in things and things[thing.behind].kind != "wifi" and thing.behind != thing.id:
                self.sees[thing.behind][thing.id] = (thing.behind_port, True)
        for switch_id, macs in seen.items():
            for mac, (port, lately) in macs.items():
                one = self.owner.get(mac)
                if one and one != switch_id and (lately or one not in self.sees[switch_id]):
                    self.sees[switch_id][one] = (port, lately)
        self.asked = [s for s in seen if s in things and seen[s]]
        self.top, self.way_out = self._find_the_way_out()

    def _find_the_way_out(self) -> tuple[str, dict[str, str]]:
        """The switch nearest the gateway, and which port on each switch leads out."""
        spread = {s: (len({port for port, _ in self.sees[s].values()}), len(self.sees[s])) for s in self.asked}
        busiest = max(self.asked, key=spread.get, default="")
        way = {}
        for switch_id in self.asked:
            sees = self.sees[switch_id]
            leads = self.gateway if self.gateway in sees else busiest if busiest != switch_id else ""
            way[switch_id] = sees[leads][0] if leads in sees else ""
            if leads and leads == self.gateway:
                self.sees[self.gateway].setdefault(switch_id, ("", True))
        return busiest, way

    def far_side(self, switch_id: str, thing_id: str) -> bool:
        """True if this switch sees that thing on any port but the one that leads out."""
        if thing_id not in self.sees[switch_id]:
            return False
        port = self.sees[switch_id][thing_id][0]
        return not port or port != self.way_out.get(switch_id)

    def nearest(self, thing_id: str) -> tuple[str, str] | None:
        """The switch this thing is plugged into and the port, or None if no switch has seen it."""
        where = [s for s in self.sees if s != thing_id and self.far_side(s, thing_id)]
        where = [s for s in where if self.sees[s][thing_id][1]] or where  # what was seen lately, if there's any
        if not where:
            return None
        # The one that's on the far side of the most others. If that doesn't settle it, the one that knows the port and sees the least.
        best = max(where, key=lambda s: (sum(self.far_side(o, s) for o in where if o != s), bool(self.sees[s][thing_id][0]), -len(self.sees[s])))
        return best, self.sees[best][thing_id][0]

    # ---------------------------------------------------------------- the steps
    def place_everything(self) -> None:
        """Step 1: put each thing on its switch and port, on its access point, or where a person said."""
        on_port: dict[tuple[str, str], list[str]] = defaultdict(list)
        for thing in self.things.values():
            told = self.chosen.get(thing.id)
            over = self.things.get(thing.behind)
            if told in self.things:
                port = self.ports.get(thing.id) or (self.sees[told][thing.id][0] if thing.id in self.sees.get(told, {}) else "")
                self.out.joins[thing.id] = Join(told, port, self.way_out.get(thing.id, ""), "told", "wifi" if self.things[told].kind == "wifi" else "cable")
            elif thing.kind in ("gateway", "outside"):
                self.out.joins[thing.id] = Join(INTERNET)
            elif thing.on in self.things:
                self.out.joins[thing.id] = Join(thing.on, link="inside")
            elif over and over.kind == "wifi" and over.id != thing.id:
                self.out.joins[thing.id] = Join(over.id, link="wifi")
            elif place := self.nearest(thing.id):
                self.out.joins[thing.id] = Join(place[0], place[1], self.way_out.get(thing.id, ""))
                if place[1]:
                    on_port[place].append(thing.id)
        for (switch_id, port), members in on_port.items():
            self.sort_out(switch_id, port, members)

    def under(self, hub: str, members: list[str], how: str = "worked out", link: str = "cable") -> None:
        """Move things from a port to whatever is really on that port."""
        for one in members:
            if one != hub:
                self.out.joins[one] = Join(hub, "", self.way_out.get(one, ""), how, link)

    def sort_out(self, switch_id: str, port: str, members: list[str]) -> None:
        """Step 2: several things on one port. Work out what's between them and the switch."""
        said = [one for one, to in self.chosen.items() if to == switch_id and self.ports.get(one) == port
                and one in self.things and self.things[one].kind in ("switch", "wifi")]
        if said:
            self.under(said[0], members, link="wifi" if self.things[said[0]].kind == "wifi" else "cable")
            return
        if len(members) < 2:
            return
        kinds = defaultdict(list)
        for one in members:
            kinds[self.things[one].kind].append(one)
        switches = sorted(kinds["switch"], key=lambda one: (-self.things[one].ports, self.things[one].name.casefold()))
        if switches:
            hub = switches[0]
            self.under(hub, members, "worked out" if len(switches) == 1 else "guess")
            for other in switches[1:]:
                self.out.ask.append({"kind": "guess", "id": other, "to": hub, "switch": switch_id, "port": port})
            return
        if kinds["wifi"]:
            wired = [one for one in kinds["device"] if self.things[one].behind]  # UniFi knows it, and says it isn't on Wi-Fi
            if len(kinds["wifi"]) == 1 and not wired:
                self.under(kinds["wifi"][0], members, "guess", "wifi")
                return
        else:
            real = self.real_ones(members)
            if len(real) < 2:
                if real:
                    self.under(real[0], members, link="inside")
                return
            phone = next((one for one in real if self.things[one].maker in DESK_PHONES), None)
            if phone and len(real) == 2:
                self.under(phone, members)
                return
        if f"{switch_id}|{port}" in self.fine:
            return
        ident = hidden_id(switch_id, port)
        self.out.hidden[ident] = (switch_id, port)
        self.out.joins[ident] = Join(switch_id, port, how="guess")
        self.under(ident, members)
        self.out.ask.append({"kind": "hidden", "id": ident, "switch": switch_id, "port": port, "count": len(members), "wifi": bool(kinds["wifi"])})

    def real_ones(self, members: list[str]) -> list[str]:
        """Leave out virtual machines, and the second and third network sockets of one NAS."""
        found: dict[str, str] = {}
        for one in sorted(members, key=lambda one: (not self.things[one].watched, min(self.things[one].macs, default=""))):
            macs = [m for m in self.things[one].macs if not made_up(m) and not m.startswith(VIRTUAL)]
            if macs:
                found.setdefault(min(macs)[:14], one)  # addresses made one after another belong to one machine
        return list(found.values())

    def tidy(self) -> Joined:
        """Step 3: join the top of the tree to the internet, break any loops, and find the middle of the map."""
        joins, things = self.out.joins, self.things
        top = self.gateway or self.top

        def follow(one: str) -> tuple[list[str], str]:
            """Everything passed on the way out from here, and where that ends: the internet, something not placed yet, or back in a circle."""
            trail = []
            while one in joins and one not in trail:
                trail.append(one)
                one = joins[one].to
            return trail, one

        if top and follow(top)[1] != INTERNET:
            joins[top] = Join(INTERNET)
        for thing in things.values():
            if thing.id not in joins and thing.kind in ("switch", "wifi") and top and self.sees.get(thing.id):
                joins[thing.id] = Join(top, own_port=self.way_out.get(thing.id, ""), how="guess")
        for one in list(joins):
            trail, end = follow(one)
            if end == INTERNET:
                continue
            # Round in a circle: let go of the least certain join in it. Otherwise it's on something that isn't placed yet, so place that.
            loose = min(trail[trail.index(end):], key=lambda i: ("guess", "worked out", "told").index(joins[i].how)) if end in trail else end
            joins[loose] = Join(top or INTERNET, own_port=self.way_out.get(loose, ""), how="guess")
        self.out.unplaced = [one for one in things if one not in joins]
        self.out.ask = [q for q in self.out.ask if q["id"] in joins and joins[q["id"]].how == "guess"]
        self.out.centre = self.middle(top)
        return self.out

    def middle(self, top: str) -> str:
        """The middle of the map: usually the main switch.

        That's found by going in from the internet for as long as one switch has
        more than half of what's left behind it. Where it stops is where the
        network spreads out.
        """
        inside, things = self.out.inside(), self.things
        if not top:  # nothing says which way is out, so go by which has the most joined straight to it
            hubs = [i for i in self.out.joins if i in things and things[i].kind in ("switch", "gateway", "wifi")]
            return max(hubs, key=lambda i: (things[i].kind != "wifi", len(inside.get(i, []))), default="")
        size = {one: len(self.out.behind(one)) + 1 for one in things if things[one].kind in ("switch", "gateway")}
        while True:
            onward = max((i for i in inside.get(top, []) if i in things and things[i].kind == "switch"), key=size.get, default="")
            if not onward or size[onward] * 2 <= size.get(top, 1) - 1:
                return top
            top = onward


def work_out(things: list[Thing], seen: dict[str, dict[str, tuple[str, bool]]], chosen: dict[str, str] | None = None,
             ports: dict[str, str] | None = None, fine: set[str] | None = None) -> Joined:
    """How everything is joined.

    `seen` is what each switch says: {switch id: {hardware address: (port, seen lately)}}.
    `chosen` and `ports` are what a person has said: {thing: what it's plugged into} and {thing: the port there}.
    `fine` holds ports where several devices are fine, as "switch id|port": there's no hidden switch.
    """
    working = _Working({t.id: t for t in things}, seen, chosen or {}, ports or {}, fine or set())
    working.place_everything()
    return working.tidy()
