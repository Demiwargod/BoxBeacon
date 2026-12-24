"""
What a switch says about itself, made sense of.

What it does:
    read_about() asks a switch the things that rarely change: what it is, its
    ports, which hardware addresses it has seen on each one, and its neighbours.
    read_now() asks what changes all the time: which ports are up, how fast,
    how much has gone through them, errors, and which are giving power.

    Every make is asked the same questions, and there is nothing here that only
    works with one of them. What does differ is how they name their ports: port
    1 is "GigabitEthernet1", "gi1", "Port 1", "eth1/0/1", "swp00" and plain "1"
    on six of them. number_ports() turns all of those into the number printed
    on the front.

    The questions are standard ones, from the documents every maker follows
    (RFC 2863 for ports, RFC 4188 and 4363 for hardware addresses, RFC 3621 for
    power, RFC 6933 for the model and version). CPU and memory have no
    standard, so those come from a short list of each maker's own.

What uses it: app/collectors/switch.py and app/switch_finder.py.
What it needs: app/snmp.py, and app/scan.py for tidying hardware addresses.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .scan import tidy_mac
from .snmp import words

# ------------------------------------------------------------------ the questions
SAYS, KIND, UP_FOR, NAME = "1.3.6.1.2.1.1.1.0", "1.3.6.1.2.1.1.2.0", "1.3.6.1.2.1.1.3.0", "1.3.6.1.2.1.1.5.0"
PORT_TYPE, PORT_NAME, PORT_LABEL = "1.3.6.1.2.1.2.2.1.3", "1.3.6.1.2.1.31.1.1.1.1", "1.3.6.1.2.1.2.2.1.2"
PORT_NOTE, PORT_MAC = "1.3.6.1.2.1.31.1.1.1.18", "1.3.6.1.2.1.2.2.1.6"
PORT_UP, PORT_SINCE = "1.3.6.1.2.1.2.2.1.8", "1.3.6.1.2.1.2.2.1.9"
PORT_SPEED, PORT_SPEED_OLD = "1.3.6.1.2.1.31.1.1.1.15", "1.3.6.1.2.1.2.2.1.5"
PORT_IN, PORT_OUT, PORT_ERRORS = "1.3.6.1.2.1.31.1.1.1.6", "1.3.6.1.2.1.31.1.1.1.10", "1.3.6.1.2.1.2.2.1.14"
PORT_IN_OLD, PORT_OUT_OLD = "1.3.6.1.2.1.2.2.1.10", "1.3.6.1.2.1.2.2.1.16"
PART_KIND, PART_SAYS, PART_MODEL, PART_VERSION, PART_FIRMWARE, PART_SERIAL = (f"1.3.6.1.2.1.47.1.1.1.1.{n}" for n in (5, 2, 13, 10, 9, 11))
OWN_MAC, SOCKET_PORT = "1.3.6.1.2.1.17.1.1.0", "1.3.6.1.2.1.17.1.4.1.2"
SEEN_BY_VLAN, SEEN = "1.3.6.1.2.1.17.7.1.2.2.1.2", "1.3.6.1.2.1.17.4.3.1.2"
PORT_VLAN, VLAN_PORTS, VLAN_PLAIN = "1.3.6.1.2.1.17.7.1.4.5.1.1", "1.3.6.1.2.1.17.7.1.4.3.1.2", "1.3.6.1.2.1.17.7.1.4.3.1.4"
NEXT_TO_MAC, NEXT_TO_NAME = "1.0.8802.1.1.2.1.4.1.1.5", "1.0.8802.1.1.2.1.4.1.1.9"
POWER = "1.3.6.1.2.1.105.1.1.1.6"  # 3 means giving power
CISCO_VLANS = "1.3.6.1.4.1.9.9.46.1.3.1.1.2"
PROCESSORS = "1.3.6.1.2.1.25.3.3.1.2"

ETHERNET = (6, 62, 69, 117)  # the kinds of port that take a network cable
MAKERS = "1.3.6.1.4.1."      # what follows is the maker's own number, given out by an international body
MAKES = {
    9: "Cisco", 11: "HP", 43: "3Com", 171: "D-Link", 207: "Allied Telesis", 259: "Edge-Core", 674: "Dell", 890: "Zyxel", 1916: "Extreme",
    2011: "Huawei", 2356: "LANCOM", 2636: "Juniper", 3955: "Linksys", 4329: "Siemens", 4526: "Netgear", 4881: "Ruijie", 6027: "Dell", 8691: "Moxa",
    10456: "Planet", 10876: "Supermicro", 11863: "TP-Link", 12356: "Fortinet", 14988: "MikroTik", 25506: "HPE", 27282: "Ubiquiti",
    28866: "TRENDnet", 29671: "Cisco Meraki", 30065: "Arista", 41112: "Ubiquiti", 42397: "Grandstream", 44194: "EnGenius", 46242: "Netonix",
    47196: "HPE Aruba", 52642: "FS",
}
# Things that answer SNMP and have network ports, but aren't switches: Linux machines, Windows, and QNAP and Synology storage.
NOT_SWITCHES = {8072, 311, 24681, 55062, 6574}
# Where each maker keeps how busy it is: maker's number -> (processor %, memory %).
BUSY = {
    890: ("1.3.6.1.4.1.890.1.15.3.2.7.0", "1.3.6.1.4.1.890.1.15.3.2.5.0"),
    11: ("1.3.6.1.4.1.11.2.14.11.5.1.9.6.1.0", ""),
    9: ("1.3.6.1.4.1.9.6.1.101.1.9.0", ""),
}
ZYXEL_VERSION, ZYXEL_MODEL, ZYXEL_SERIAL = "1.3.6.1.4.1.890.1.15.3.1.6.0", "1.3.6.1.4.1.890.1.15.3.1.11.0", "1.3.6.1.4.1.890.1.15.3.1.12.0"


# ------------------------------------------------------------------ what comes out
@dataclass
class Port:
    """One port on the front of a switch."""

    index: str                    # the number the switch uses for it inside
    number: str                   # the number printed on the front: "23", or "2/23" in a stack
    unit: int = 1                 # which switch in a stack
    name: str = ""                # what the switch calls it
    note: str = ""                # something typed on the switch for this port
    fibre: bool = False
    vlan: int = 0                 # the VLAN of whatever is plugged in
    tagged: list[int] = field(default_factory=list)


@dataclass
class About:
    """What rarely changes about a switch."""

    name: str
    make: str
    model: str
    version: str
    serial: str
    says: str                     # how it describes itself, whole
    ports: list[Port]
    own_macs: set[str]            # its own hardware addresses
    seen: dict[str, str]          # a hardware address -> the number of the port it's on
    next_to: dict[str, str]       # a hardware address -> the name its owner gave itself
    has_list: bool                # False when the switch can't say what's on each port


@dataclass
class Now:
    """What changes all the time: each of these is by the port's inside number."""

    up_for: float | None = None                                # seconds since it was switched on
    up: set[str] = field(default_factory=set)
    speed: dict[str, int] = field(default_factory=dict)        # Mb/s
    since: dict[str, float] = field(default_factory=dict)      # how many seconds ago the port last went up or down
    came_in: dict[str, int] = field(default_factory=dict)      # bytes from what's plugged in, since it was switched on
    went_out: dict[str, int] = field(default_factory=dict)     # bytes to it
    errors: dict[str, int] = field(default_factory=dict)
    power: set[str] = field(default_factory=set)               # numbers from the switch's own list of powered ports
    cpu: int | None = None
    memory: int | None = None


# ------------------------------------------------------------------ names and numbers of ports
NOT_A_PORT = re.compile(r"vlan|mgmt|manage|\bmg\b|\bmeth|\boob|bluetooth|loopback|internal|\bcpu|stack|\btrunk|\blag|channel|bond|swif|cmif|enif|vtss|/s\d"
                        r"|^(eth|em|enet|lo|fa|bl|ap)\d*$", re.IGNORECASE)
FIBRE = re.compile(r"sfp|fib(er|re)|xfp", re.IGNORECASE)
ON_UNIT = re.compile(r"port\s*0*(\d+) on unit (\d+)", re.IGNORECASE)


def numbers(found: dict) -> dict[str, int]:
    """Only the answers that are whole numbers, where they all should be: something faulty can send anything."""
    return {line: value for line, value in found.items() if isinstance(value, int)}


def percent(value) -> int | None:
    """How busy something is, from 0 to 100. A few switches say it in words: "12"."""
    said = value if isinstance(value, int) else int(text) if (text := words(value)).isdecimal() and len(text) < 4 else -1
    return said if 0 <= said <= 100 else None


def by_number(index: str) -> tuple:
    """Sorts "2" before "10", and "1.9" before "1.10"."""
    return tuple(int(n) for n in re.findall(r"\d+", index))


def number_ports(names: dict[str, str]) -> list[Port]:
    """Work out the number on the front for each port, from what the switch calls them.

    The last number in the name is nearly always the one on the front, and in a stack the
    first says which switch it is. When that gives two ports the same number (a switch with
    "gi1" and "te1", say), they're counted in the switch's own order instead.
    """
    kept: list[tuple[str, str, list[int]]] = []
    for index in sorted(names, key=by_number):
        name = re.split(r"\s*:\s", names[index])[0]
        on_unit = ON_UNIT.search(name)
        numbers = [int(on_unit[2]), int(on_unit[1])] if on_unit else [int(n) for n in re.findall(r"\d+", name)]
        if numbers and not NOT_A_PORT.search(name):
            kept.append((index, name, numbers))
    if not kept:
        return []
    usual = Counter(len(numbers) for _, _, numbers in kept).most_common(1)[0][0]
    kept = [k for k in kept if len(k[2]) >= usual]  # "Fa0" beside "Gi1/0/1" is for looking after the switch, not a port on its front
    in_unit = Counter(numbers[0] for _, _, numbers in kept if len(numbers) > 1)
    stack = len(in_unit) > 1 and min(in_unit.values()) >= 4
    units: dict[int, list] = {}
    for index, name, numbers in kept:
        units.setdefault(numbers[0] if stack else 1, []).append((index, name, numbers[-1] + (1 if name.lower().startswith("swp") else 0)))
    ports = []
    for unit, members in sorted(units.items()):
        clash = len({number for _, _, number in members}) < len(members)
        for place, (index, name, number) in enumerate(members, 1):
            number = place if clash else number
            ports.append(Port(index, f"{unit}/{number}" if stack else str(number), unit, names[index], fibre=bool(FIBRE.search(names[index]))))
    return sorted(ports, key=lambda port: by_number(port.number) if stack else (int(port.number),))


def maker_number(kind) -> int:
    """The maker's number in a switch's own description of its kind, or 0."""
    text = str(kind or "")
    first = text.removeprefix(MAKERS).split(".")[0] if text.startswith(MAKERS) else ""
    return int(first) if first.isdigit() else 0


def make_of(number: int, says: str) -> str:
    """The maker's name. A few describe themselves better in words than in numbers."""
    for name in ("Allied Telesis", "Supermicro", "TP-Link", "Netgear", "Zyxel", "D-Link", "Cisco", "Ubiquiti"):
        if name.lower().replace("-", "") in says.lower().replace("-", ""):
            return name
    if says.startswith(("USW", "US-")):
        return "Ubiquiti"
    return MAKES.get(number, "")


def model_in(says: str) -> str:
    """The model from a switch's description of itself: the first word with both letters and numbers in it."""
    for word in re.split(r"[\s,;()]+", says):
        a_version, a_speed = word.count(".") > 1 or re.match(r"(?i)v?\d+(\.|$)|[a-z]{1,3}_\d+_", word), re.match(r"(?i)\d+-?(p|port|g|gb|ge|gbe|gbt|x\d+g)s?$", word)
        if 4 <= len(word) <= 32 and re.search(r"[A-Za-z]", word) and re.search(r"\d", word) and not a_version and not a_speed:
            return word.strip("-_")
    return ""


def version_in(says: str) -> str:
    """The version from a switch's description of itself, or ""."""
    number = r"((?:[A-Z]{1,3}\.)?\d[\w.()-]*)"
    found = re.search(r"(?i:version|firmware|revision|\bfw)\W*(?i:revision\W*)?[vV]?" + number, says) or re.search(r"(?<![\w.])(?:[\w-]*[_ ])?[vV]?(\d+\.\d+\.[\w.()-]+)", says)
    return found[1].rstrip(".,)") if found else ""


def tidy_version(text: str) -> str:
    """A version without its date and its leading V: "V2.80(ABTQ.0) | 08/14/2023" becomes "2.80(ABTQ.0)"."""
    text = text.split("|")[0].strip()
    if re.match(r"[A-Za-z]{4,}.*\s[vV]?\d+\.\d", text):  # "FortiSwitch-148F v7.6.0,build1015"
        text = version_in(text) or text
    return re.sub(r"^[vV](?:ersion)?[ .]*(?=\d)", "", text)[:60]


# ------------------------------------------------------------------ hardware addresses
def mac_from(index: str) -> str:
    """A hardware address from the last six numbers of a line."""
    parts = index.split(".")[-6:]
    return tidy_mac("".join(f"{int(p):02x}" for p in parts)) if len(parts) == 6 and all(p.isdigit() and int(p) < 256 for p in parts) else ""


def group_address(mac: str) -> bool:
    """True for an address that means "several devices at once", which no single device has."""
    return bool(int(mac[1], 16) & 1)


def place_macs(lines: dict[str, int], sockets: dict[str, int], ports: list[Port]) -> dict[str, str]:
    """Which port each hardware address is on.

    The list gives a socket number, which a second list turns into a port. Some makes leave
    lines out of the second list, or count from one in the first: then it's the port in that place.
    """
    by_index, seen = {p.index: p.number for p in ports}, {}
    for line, socket in lines.items():
        mac = mac_from(line)
        if not mac or group_address(mac) or not socket:
            continue
        number = by_index.get(str(sockets.get(str(socket), socket)))
        if number is None and str(socket) not in sockets and 0 < socket <= len(ports):
            number = ports[socket - 1].number
        if number is not None:
            seen[mac] = number
    return seen


def bits(value) -> set[int]:
    """The numbers switched on in a row of bits: the first bit is port 1."""
    return {8 * place + bit + 1 for place, byte in enumerate(value if isinstance(value, bytes) else b"") for bit in range(8) if byte & (128 >> bit)}


def add_vlans(ports: list[Port], sockets: dict[str, int], own: dict, everyone: dict, plain: dict) -> None:
    """Note each port's own VLAN, and any others it carries."""
    socket_of = {str(port): int(socket) for socket, port in sockets.items() if socket.isdecimal()}
    for port in ports:
        socket = socket_of.get(port.index)
        if socket is None:
            continue
        port.vlan = own.get(str(socket)) or 0
        if len(everyone) <= 200:
            port.tagged = sorted(int(vlan) for vlan, members in everyone.items() if vlan.isdigit() and int(vlan) != port.vlan
                                 and socket in bits(members) and socket not in bits(plain.get(vlan)))


# ------------------------------------------------------------------ asking
async def read_about(snmp, host: str, name: str) -> About:
    """Everything that rarely changes. `snmp` is an app.snmp.Snmp; `name` is the read-only name it answers to."""
    async def walk(heading: str, who: str = name) -> dict:
        """One heading, from this switch."""
        return await snmp.walk(host, who, heading)

    says, kind, called, own = await snmp.get(host, name, SAYS, KIND, NAME, OWN_MAC)
    says, number = words(says), maker_number(kind)
    types, short, long, notes, macs = [await walk(h) for h in (PORT_TYPE, PORT_NAME, PORT_LABEL, PORT_NOTE, PORT_MAC)]
    ports = number_ports({i: words(short.get(i)) or words(long.get(i)) for i, t in types.items() if t in ETHERNET})
    fibre = {port.index for port in ports if FIBRE.search(words(long.get(port.index)))}
    for port in ports:
        port.note = words(notes.get(port.index))[:60]
        # When every port's description has "SFP" in it, that's the name of the switch, not of the port.
        port.fibre = port.fibre or (port.index in fibre and len(fibre) < len(ports))
    sockets = numbers(await walk(SOCKET_PORT))
    lines = numbers(await walk(SEEN_BY_VLAN)) or numbers(await walk(SEEN))
    seen = place_macs(lines, sockets, ports)
    if not seen and number == 9:
        # Cisco's larger switches keep a separate list for each VLAN, and give it to "name@vlan".
        for vlan in [v.split(".")[-1] for v, state in (await walk(CISCO_VLANS)).items() if state == 1][:60]:
            seen.update(place_macs(numbers(await walk(SEEN, f"{name}@{vlan}")), numbers(await walk(SOCKET_PORT, f"{name}@{vlan}")), ports))
    add_vlans(ports, sockets, numbers(await walk(PORT_VLAN)), await walk(VLAN_PORTS), await walk(VLAN_PLAIN))
    neighbours = await walk(NEXT_TO_NAME)
    next_to = {tidy_mac(mac.hex()): words(neighbours.get(line)) for line, mac in (await walk(NEXT_TO_MAC)).items() if isinstance(mac, bytes) and len(mac) == 6}

    kinds, sayings, models, versions, firmwares, serials = [
        await walk(h) for h in (PART_KIND, PART_SAYS, PART_MODEL, PART_VERSION, PART_FIRMWARE, PART_SERIAL)]
    # Its fans, power supplies and plug-in parts are listed as well. The whole switch is kind 3, and in a stack kind 11 is the stack.
    whole = sorted((i for i, k in kinds.items() if k in (3, 11)), key=lambda i: (kinds[i] != 3, by_number(i)))
    main = whole or sorted({*models, *versions, *firmwares}, key=by_number)[:1]

    def first(values: dict, parts: list[str] | None = None) -> str:
        """The first of these that says something, starting with the whole switch."""
        return next((w for i in parts or main if (w := words(values.get(i))) and w.lower() not in ("none", "n/a", "<private>")), "")

    every_part = [*main, *sorted({*versions, *firmwares, *serials} - {*main}, key=by_number)]
    model, version, serial = first(models), first(versions) or first(firmwares) or first(firmwares, every_part), first(serials, every_part)
    if number == 890:
        exact, better, maybe = await snmp.get(host, name, ZYXEL_VERSION, ZYXEL_MODEL, ZYXEL_SERIAL)
        version, model, serial = words(exact) or version, words(better) or model, words(maybe) or serial
        if model.startswith("GS1900-"):  # the odd two at the end of this family are for fibre
            for port in ports:
                port.fibre = len(ports) in (10, 26, 50) and int(port.number) > len(ports) - 2
    own_macs = {tidy_mac(value.hex()) for value in [own, *macs.values()] if isinstance(value, bytes) and len(value) == 6} - {""}
    return About(name=words(called), make=make_of(number, says), model=model or model_in(says) or model_in(first(sayings)), version=tidy_version(version or version_in(says)),
                 serial=serial, says=says, ports=ports, own_macs=own_macs, seen={m: p for m, p in seen.items() if m not in own_macs},
                 next_to={m: n for m, n in next_to.items() if m}, has_list=bool(lines))


def is_switch(kind, about: About) -> bool:
    """True for a switch, rather than a NAS, a printer or a server that also answers."""
    return len(about.ports) >= 4 and maker_number(kind) not in NOT_SWITCHES


async def read_now(snmp, host: str, name: str, ports: list[Port], maker: int = 0) -> Now:
    """What's happening on the ports at this moment."""
    cpu_at, memory_at = BUSY.get(maker, ("", ""))
    up_for, *busy = await snmp.get(host, name, UP_FOR, *filter(None, (cpu_at, memory_at)))
    up_for = up_for if isinstance(up_for, int) else None
    now, wanted = Now(None if up_for is None else up_for / 100), {p.index for p in ports}
    up, since, speed, came, went, errors, power = [
        numbers(await snmp.walk(host, name, h)) for h in (PORT_UP, PORT_SINCE, PORT_SPEED, PORT_IN, PORT_OUT, PORT_ERRORS, POWER)]
    if not any(speed.values()):  # an older switch: its speeds are in bits, and it counts bytes in small numbers
        speed = {i: v // 1_000_000 for i, v in numbers(await snmp.walk(host, name, PORT_SPEED_OLD)).items()}
    if not came:
        came, went = numbers(await snmp.walk(host, name, PORT_IN_OLD)), numbers(await snmp.walk(host, name, PORT_OUT_OLD))
    now.up = {i for i, state in up.items() if state == 1 and i in wanted}
    now.speed, now.came_in, now.went_out, now.errors = ({i: v for i, v in found.items() if i in wanted} for found in (speed, came, went, errors))
    if up_for is not None:
        now.since = {i: max(0.0, (up_for - v) / 100) for i, v in since.items() if i in wanted}
    # Power has its own list, numbered by the port's inside number on some makes and its place on the front on others.
    giving = {line.split(".")[-1] for line, state in power.items() if state == 3}
    everyone = {line.split(".")[-1] for line in power}
    now.power = giving & wanted if everyone <= wanted else {p.index for place, p in enumerate(ports, 1) if str(place) in giving}
    now.cpu, now.memory = [*map(percent, busy), None, None][:2]
    if now.cpu is None:
        loads = [v for v in map(percent, (await snmp.walk(host, name, PROCESSORS)).values()) if v is not None]
        now.cpu = round(sum(loads) / len(loads)) if loads else None
    return now
