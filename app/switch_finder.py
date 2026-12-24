"""
Finding the switches on your network, and saying what each one needs.

What it does:
    Asks every address that's in use one polite question, using the read-only
    name made up for you, then any others you've given, then "public", which is
    what many switches answer to when they're new. Any that answer and turn out
    to be switches set themselves up.

    The ones it knows are there but that say nothing are listed with the steps
    to switch SNMP on, in the words that make uses. The rest, that can't be
    asked at all, are added by hand once.

    Nothing is asked until an admin presses the button, and nothing is changed
    on any switch: Box Beacon only knows how to read.

What uses it: app/api_network.py (the Find switches page).
What it needs: app/snmp.py, app/switch_ports.py and app/settings.py, and app/scan.py for what's on the network.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import time

from .scan import maker_of
from .snmp import NoAnswer, Snmp
from .switch_ports import KIND, NAME, SAYS, is_switch, read_about

EVERYONES = "public"      # the name many switches come with. Anyone can guess it.
AT_ONCE = 48
MOST = 1200               # addresses in one look
# Makers whose network kit is worth asking about when it says nothing. Others (TP-Link, say) also make plugs and
# light bulbs, so those are only listed when the name sounds like a switch.
SWITCH_MAKERS = {"Zyxel", "Netgear", "D-Link", "Cisco", "MikroTik", "Juniper", "Fortinet", "Allied Telesis"}
SOUNDS_LIKE = re.compile(r"switch|\b(sg|gs|tl-s|dgs|usw|css|crs|jgs|xgs|xs)-?\d", re.IGNORECASE)

# Where each make keeps SNMP. *Stars* mark the words to look for on its screen.
STEPS = {
    "Zyxel": ("a Zyxel GS1900", [
        "Go to *Configuration, Management, SNMP*.",
        "On *Global*, set State to enabled and press Apply.",
        "On *Community*, press Add, paste your name, choose *Read-Only* and press Apply. Then remove *public*.",
        "Press *Save*, top right. The switch forgets if you don't."]),
    "Netgear": ("a Netgear smart switch", [
        "Go to *System, SNMP, SNMP V1/V2, Community Configuration*.",
        "Paste your name as the Community Name, choose *Read Only* and set Status to *Enable*.",
        "Press *Add*, then remove *public* and *private*."]),
    "TP-Link": ("a TP-Link Omada or JetStream switch", [
        "Go to *Maintenance, SNMP, Global Config* and switch SNMP on.",
        "Go to *SNMP v1/v2c* and add a community: paste your name and choose *read-only*.",
        "Press *Save* at the top. The switch forgets if you don't."]),
    "Cisco": ("a Cisco Business switch", [
        "Go to *Security, TCP/UDP Services*, tick *SNMP Service* and press Apply.",
        "Go to *SNMP, Communities*, press Add, paste your name and choose *Read Only*.",
        "Press the flashing *Save* at the top. The switch forgets if you don't."]),
    "D-Link": ("a D-Link smart switch", [
        "Go to *Management, SNMP, SNMP Global Settings* and switch SNMP on.",
        "Go to *SNMP Community Table Settings*, paste your name and choose *Read Only*.",
        "Remove *public* and *private*, then *Save* from the menu at the top."]),
    "": ("most managed switches", [
        "Find *SNMP*. It's usually under Management, System or Maintenance.",
        "Switch SNMP on. If it asks which version, choose *v2c*.",
        "Add a community: paste your name and choose *read-only*. Remove *public* and *private* if they're there.",
        "Save the settings, or the switch may forget them when it restarts."]),
}

# Switches people add by hand: make, model, ports, their speed in Mb/s, uplinks, their speed, and whether it gives power.
MODELS = [
    ("Zyxel", "GS1200-5", 5, 1000, 0, 1000, False), ("Zyxel", "GS1200-8", 8, 1000, 0, 1000, False), ("Zyxel", "GS1200-5HP", 5, 1000, 0, 1000, True),
    ("Zyxel", "GS1200-8HP", 8, 1000, 0, 1000, True), ("Zyxel", "GS1100-16", 16, 1000, 0, 1000, False), ("Zyxel", "GS1100-24", 24, 1000, 0, 1000, False),
    ("Netgear", "GS105", 5, 1000, 0, 1000, False), ("Netgear", "GS108", 8, 1000, 0, 1000, False), ("Netgear", "GS116", 16, 1000, 0, 1000, False),
    ("Netgear", "GS305", 5, 1000, 0, 1000, False), ("Netgear", "GS308", 8, 1000, 0, 1000, False), ("Netgear", "GS316", 16, 1000, 0, 1000, False),
    ("TP-Link", "TL-SG105", 5, 1000, 0, 1000, False), ("TP-Link", "TL-SG108", 8, 1000, 0, 1000, False), ("TP-Link", "TL-SG116", 16, 1000, 0, 1000, False),
    ("TP-Link", "TL-SG1005P", 5, 1000, 0, 1000, True), ("TP-Link", "TL-SG1008P", 8, 1000, 0, 1000, True),
    ("D-Link", "DGS-105", 5, 1000, 0, 1000, False), ("D-Link", "DGS-108", 8, 1000, 0, 1000, False),
]


def steps_for(maker: str, host: str) -> dict:
    """What to press on a switch to let Box Beacon read it."""
    about, steps = STEPS.get(maker) or STEPS[""]
    return {"for": about, "steps": [f"Open *{host}* and sign in to the switch.", *steps]}


class SwitchFinder:
    """Looks for switches, and remembers what it found."""

    def __init__(self, settings, scan, make_snmp=lambda: Snmp(timeout=1.5, tries=2)):
        """`make_snmp()` gives something to ask with. Tests swap in their own."""
        self.settings, self.scan, self.make_snmp = settings, scan, make_snmp
        self.progress: tuple[int, int] | None = None     # (addresses asked, addresses in all) while looking
        self.looked_at: float | None = None
        self.silent: list[str] = []                      # addresses that said nothing
        self.others = 0                                  # things that answered, but aren't switches

    def names(self) -> list[str]:
        """The names to try, yours first."""
        return list(dict.fromkeys([self.settings.snmp_name(), *self.settings.values["switches"]["also"], EVERYONES]))

    def addresses(self) -> list[str]:
        """Every address worth asking: what's known to be there first, then the rest of the networks chosen for the scan, while there's room."""
        known = {a for a in (*self.scan.macs, *(row[0] for row in self.scan.db.execute("SELECT address FROM found WHERE ignored = 0"))) if self._usable(a)}
        networks = map(ipaddress.ip_network, self.settings.values["scan"]["networks"])
        rest = {str(ip) for network in networks for ip in network.hosts()} - known
        in_order = lambda addresses: sorted(addresses, key=ipaddress.ip_address)  # noqa: E731
        return [*in_order(known), *in_order(rest)][:MOST]

    @staticmethod
    def _usable(address: str) -> bool:
        """Only ever ask private addresses: never something out on the internet."""
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            return False
        return ip.version == 4 and ip.is_private and not ip.is_loopback and not ip.is_link_local

    async def answers_to(self, snmp, host: str, name: str):
        """What kind of thing answers at this address to this name, or None for silence."""
        try:
            says, kind, _ = await snmp.get(host, name, SAYS, KIND, NAME)
        except Exception:  # silence, an address that can't be reached, or an answer that makes no sense
            return None
        return kind or says

    async def ask(self, snmp, host: str) -> str:
        """Ask one address with every name at once. Returns "switch", "other" or "silent"; a switch is added to Settings."""
        names = self.names()
        kinds = await asyncio.gather(*(self.answers_to(snmp, host, name) for name in names))
        name, kind = next(((name, kind) for name, kind in zip(names, kinds) if kind is not None), ("", None))  # yours, if it knows several
        if kind is None:
            return "silent"
        try:
            about = await read_about(snmp, host, name)
        except (NoAnswer, OSError):
            return "silent"
        except Exception as err:  # something faulty can answer anything, and it mustn't stop the search for the others
            print(f"[switches] {host} answered in a way that can't be read: {err!r}")
            return "other"
        if not is_switch(kind, about):
            return "other"
        ident = min(about.own_macs, default="").replace(":", "") or re.sub(r"[^0-9]+", "-", host)
        self.settings.add_switch(ident, host, name)
        return "switch"

    async def look(self, leave_out: set[str], hosts: list[str] | None = None) -> int:
        """Ask everything, or just these addresses. Returns how many switches answered."""
        if self.progress:
            return 0
        hosts = [h for h in (self.addresses() if hosts is None else hosts) if h not in leave_out]
        snmp, answers = self.make_snmp(), {}
        self.progress = (0, len(hosts))
        try:
            for start in range(0, len(hosts), AT_ONCE):
                batch = hosts[start:start + AT_ONCE]
                answers.update(zip(batch, await asyncio.gather(*(self.ask(snmp, host) for host in batch))))
                self.progress = (min(start + AT_ONCE, len(hosts)), len(hosts))
        finally:
            self.progress = None
            snmp.close()
        self.looked_at = time.time()
        found = [h for h, answer in answers.items() if answer == "switch"]
        self.silent = sorted({*self.silent, *(h for h, answer in answers.items() if answer == "silent")} - {h for h, answer in answers.items() if answer != "silent"})
        self.others = sum(answer == "other" for answer in answers.values())
        return len(found)

    def need_something(self, leave_out: set[str]) -> list[dict]:
        """Switches that are there but say nothing, each with its steps."""
        ignored = set(self.settings.values["switches"]["not_switches"])
        rows = []
        for host in self.silent:
            maker, name = maker_of(self.scan.macs.get(host, "")), self.scan.names.get(host, "")
            likely = maker in SWITCH_MAKERS or SOUNDS_LIKE.search(name)
            if likely and host not in leave_out and f"host|{host}" not in ignored:
                rows.append({"host": host, "name": name or f"{maker} at {host}".strip(), "maker": maker, **steps_for(maker, host)})
        return rows


