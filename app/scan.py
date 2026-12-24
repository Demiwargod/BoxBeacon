"""
Network scan: what's on your network that Box Beacon isn't watching yet.

What it does:
    Looks at every address on the networks you choose and lists the ones that
    answer, leaving out everything already watched. For each it works out:

      * a name, from your network's own name server or from UniFi;
      * the maker, from its name or its hardware (MAC) address. The whole
        public list of makers is kept here, so no website is asked;
      * what it probably is (a smart plug, a printer...), so it can be put
        under the right heading, in a group with others like it.

    It only knocks: a ping, then a try at a few common ports. A printer is also
    asked its make and model (app/ipp.py). Nothing is changed on any of them.
    Only private addresses can be scanned, and nothing is scanned until an
    admin presses Scan now or turns on the hourly scan.

    Inside Docker, Box Beacon can't see hardware addresses for itself. The
    Python agents can: each one sends the list its machine has built up
    (app/main.py passes it to learn()). UniFi knows them too, on every network
    it looks after, so it can say when there's a network that isn't scanned.

What uses it: app/main.py and app/api_new_devices.py (the New devices screen), and
app/network.py (names and makers on the Map).
What it needs: the database from app/store.py, app/makers.txt, app/all_makers.txt,
app/catalogue.py and app/ipp.py.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import shutil
import socket
import sqlite3
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import cache, lru_cache
from pathlib import Path

import httpx

from . import ipp
from .catalogue import look_up, maker_in

MAX_ADDRESSES = 4096       # sixteen networks ending in /24: a few minutes' work
AT_ONCE = 64               # addresses looked at together
KEEP_DAYS = 30             # forget something not seen for this long
SAME_BOX = 4               # hardware addresses this close together belong to one machine
SCAN_EVERY = 3600
MOST_KNOWN = 20_000        # addresses remembered: several times what can be scanned. An agent someone wrote could make up millions
MAC = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")
# Ports that give away what something is, or that are often open: Windows sharing, web pages,
# printers (three ways to print), remote desktop, an iPhone's sync port, and secure shell.
PRINTER_PORTS = (9100, 631, 515)
PORTS = (445, 80, 443, *PRINTER_PORTS, 3389, 62078, 22)

# What a device might be: key -> (words for the screen, the type to suggest, which steps to show, words for several).
KINDS = {
    "mac": ("Mac", "computer", "mac", "Macs"),
    "windows": ("Windows PC", "computer", "windows", "Windows PCs"),
    "pi": ("Raspberry Pi", "server", "linux", "Raspberry Pis"),
    "linux": ("Linux machine", "server", "linux", "Linux machines"),
    "storage": ("NAS", "storage", "watch", "NAS storage"),
    "printer": ("Printer", "printer", "watch", "printers"),
    "printer3d": ("3D printer", "printer3d", "watch", "3D printers"),
    "ups": ("UPS", "ups", "watch", "UPS units"),
    "network": ("Network kit", "switch", "watch", "network kit"),
    "mobile": ("Phone or tablet", "mobile", "watch", "phones and tablets"),
    "tablet": ("Tablet", "tablet", "watch", "tablets"),
    "phone": ("Desk phone", "phone", "watch", "desk phones"),
    "camera": ("Camera", "camera", "watch", "cameras"),
    "recorder": ("CCTV recorder", "recorder", "watch", "CCTV recorders"),
    "plug": ("Smart plug", "plug", "watch", "smart plugs"),
    "smartswitch": ("Smart switch", "smartswitch", "watch", "smart switches"),
    "light": ("Light", "light", "watch", "lights"),
    "doorbell": ("Doorbell", "doorbell", "watch", "doorbells"),
    "alarm": ("Alarm", "alarm", "watch", "alarms"),
    "heating": ("Heating", "heating", "watch", "heating"),
    "energy": ("Energy monitor", "energy", "watch", "energy monitors"),
    "speaker": ("Speaker", "speaker", "watch", "speakers"),
    "tv": ("TV or screen", "tv", "watch", "TVs and screens"),
    "hub": ("Smart hub", "hub", "watch", "smart hubs"),
    "appliance": ("Appliance", "appliance", "watch", "appliances"),
    "smart": ("Smart device", "smart", "watch", "smart devices"),
    "unknown": ("Not sure", "other", "watch", "devices"),
}
# The kind to use for a type in app/catalogue.py, where they go by different names.
KIND_OF_TYPE = {"wifi": "network", "router": "network", "firewall": "network", "switch": "network", "server": "linux", "computer": "windows"}
MAKER_KINDS = {
    "printer": ("Brother", "Canon", "Epson", "Kyocera", "Ricoh", "Xerox", "Lexmark", "Konica Minolta", "Zebra"),
    "printer3d": ("Bambu Lab", "Flashforge", "Formlabs", "MakerBot", "Prusa", "QIDI", "UltiMaker"),
    "camera": ("Hikvision", "Dahua", "Reolink", "Axis", "Hanwha", "Arlo", "EZVIZ", "Swann", "Uniview", "Wyze"),
    "doorbell": ("Ring",),
    "storage": ("QNAP", "Synology"),
    "network": ("Ubiquiti", "TP-Link", "Netgear", "D-Link", "Zyxel", "DrayTek", "MikroTik", "Cisco", "Fortinet", "Sophos",
                "WatchGuard", "SonicWall", "Ruckus", "Juniper", "Linksys", "AVM Fritz", "eero", "Sky"),
    "ups": ("APC", "Eaton", "Victron"),
    "phone": ("Yealink", "Poly", "Grandstream", "Snom"),
    "speaker": ("Sonos", "Bose", "Denon"),
    "tv": ("Roku", "LG", "Hisense"),
    "heating": ("Tado", "ecobee", "Honeywell", "Google Nest"),
    "alarm": ("Ajax", "Yale"),
    "energy": ("Enphase", "SolarEdge", "myenergi", "Octopus", "Tesla"),
    "hub": ("Philips Hue", "SmartThings", "Aqara", "Lightwave"),
    "light": ("WiZ", "Nanoleaf"),
    "appliance": ("Roborock", "iRobot", "Dyson", "Miele", "Bosch"),
    # The last line are makers of the Wi-Fi chips inside plugs, bulbs and cameras sold under hundreds of names.
    "smart": ("Meross", "Espressif", "Tuya", "Shelly", "Somfy", "Amazon", "BroadLink", "SwitchBot", "Netatmo", "Nintendo",
              "Texas Instruments", "Shenzhen Bilian Electronic", "Shanghai High-Flying Electronics", "Shenzhen Ai-Thinker Technology", "Beken"),
    "windows": ("Dell", "Lenovo", "Microsoft", "Acer", "MSI"),
    "pi": ("Raspberry Pi",),
    "mobile": ("OnePlus", "Fairphone", "Nothing", "OPPO", "Xiaomi", "Motorola"),
}
NAME_KINDS = (  # what tells one computer from another; the catalogue knows everything else
    ("mac", r"macbook|imac|mac-?mini|macstudio|\bmac\b"), ("windows", r"^(desktop|laptop|win|pc)-|-(pc|laptop)$|surface"), ("pi", r"raspberry|^pi\d*$|^rpi"),
    ("linux", r"ubuntu|debian|proxmox|server|srv"))


def _load_makers(file: str) -> dict[str, str]:
    """Read a list of makers: the first 6 characters of a hardware address (7 or 9 for a small maker) -> the maker."""
    makers = {}
    for line in (Path(__file__).parent / file).read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            name, _, starts = line.partition(": ")
            makers.update(dict.fromkeys(starts.split(), name))
    return makers


MAKERS = _load_makers("makers.txt")


@cache
def everyone_else() -> dict[str, str]:
    """The other 30,000 makers. Read when it's first needed, as it takes a small machine a moment."""
    return _load_makers("all_makers.txt")


def tidy_mac(text) -> str:
    """A hardware address in one form, aa:bb:cc:dd:ee:ff, or "" if it isn't a usable one."""
    digits = re.sub(r"[^0-9a-f]", "", str(text or "").lower())
    mac = ":".join(digits[i:i + 2] for i in range(0, 12, 2)) if len(digits) == 12 else ""
    return mac if MAC.match(mac) and mac not in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff") else ""


def made_up(mac: str) -> bool:
    """True for a random address, which phones and tablets use so they can't be followed about."""
    return bool(mac) and mac[1] in "26ae"


@lru_cache(maxsize=20_000)
def maker_of(mac: str) -> str:
    """The company that made it, or "" when it isn't known or the address is a random one."""
    if not mac or made_up(mac):
        return ""
    starts = [mac.replace(":", "")[:length] for length in (9, 7, 6)]  # a small maker shares its first 6 characters with others
    return next((makers[start] for makers in (MAKERS, everyone_else()) for start in starts if start in makers), "")


def type_by_name(name: str) -> str:
    """The type a name gives away, a key of app/device_types.py's TYPES, or "" when it doesn't say."""
    plain = str(name or "").split(".")[0].lower()
    entry = look_up(plain) if plain else None
    return entry["type"] if entry else ""


def kind_by_name(name: str) -> str:
    """What a name gives away: a key of KINDS, or "" when it doesn't say."""
    plain, known = str(name or "").split(".")[0].lower(), type_by_name(name)
    kind = KIND_OF_TYPE.get(known, known)
    if kind in ("", "windows", "linux"):  # a computer of some sort: which?
        kind = next((k for k, pattern in NAME_KINDS if re.search(pattern, plain)), kind)
    return kind if kind in KINDS else ""


def guess(name: str, mac: str, ports: set[int]) -> str:
    """What it probably is: a key of KINDS."""
    if by_name := kind_by_name(name):
        return by_name
    if 62078 in ports:
        return "mobile"
    maker = maker_of(mac)
    by_maker = next((kind for kind, names in MAKER_KINDS.items() if maker in names), "")
    if by_maker in ("storage", "network"):  # a NAS or a router can offer to print, but that isn't what it is
        return by_maker
    if ports & set(PRINTER_PORTS):
        return "printer"
    if by_maker:
        return by_maker
    if 3389 in ports or 445 in ports:
        return "windows"
    if maker == "Apple":
        return "mac" if 22 in ports or 445 in ports else "mobile"
    if made_up(mac):
        return "mobile"
    return "linux" if 22 in ports else "unknown"


def real_name(name, mac: str) -> str:
    """A name, or "" when it's only a hardware address written out: that's how UniFi says it hasn't been given one."""
    name = str(name or "").strip()
    written_out = MAC.match(name.lower().replace("-", ":")) or (mac and name.lower() == mac.replace(":", ""))
    return "" if written_out else name


def without_tail(name: str, mac: str) -> str:
    """A name without the end of its hardware address, which UniFi adds to tell things apart: "Studio-NAS 0e:55" is "Studio-NAS"."""
    return name.removesuffix(mac[-5:]).strip() if mac else name


def same_box(one: str, other: str) -> bool:
    """True for two network sockets of one machine: they're numbered one after another when it's made."""
    return bool(one and other) and one[:8] == other[:8] and abs(int(one.replace(":", ""), 16) - int(other.replace(":", ""), 16)) < SAME_BOX


def stand_in(kind: str, maker: str, mac: str, address: str = "") -> str:
    """What to call something that has no name: "Hikvision camera 0c:22", "Phone or tablet 0b:33", "Unnamed device 0d:44"."""
    words = KINDS[kind][0] if kind != "unknown" else "device" if maker else "Unnamed device"
    if maker and not words.startswith(maker):
        # "Smart plug" becomes "Meross smart plug", but a TV, a 3D printer and a Mac keep their capitals.
        keep = kind in ("mac", "windows", "pi", "linux") or words[1:2].isupper()
        words = f"{maker} {words if keep else words[0].lower() + words[1:]}"
    return " ".join(filter(None, (words[:50], mac[-5:] or address)))


def group_of(kind: str, maker: str) -> str:
    """What to call several of the same sort: "Meross smart plugs", or "Smart plugs" when the maker isn't known."""
    many = KINDS[kind][3]
    if maker and not many.startswith(maker):
        return f"{maker} {many}"
    return "Not recognised" if kind == "unknown" else many[0].upper() + many[1:]


def about(name, mac: str, address: str = "", stored: str = "unknown", model: str = "", maker: str = "") -> dict:
    """Everything that can be worked out about something nobody has told us about: what to call it, what it is and who made it.

    `stored` is what the last scan made of it, from its open ports. The rest
    is worked out afresh each time, so anything learnt since counts at once.
    """
    name = real_name(name, mac).split(".")[0]
    if model and (not name or (mac and mac[-5:].replace(":", "") in name.lower().replace(":", ""))):
        name = model  # rather than one it made up from its own hardware address, like "BRW0080770A0B0C"
    kind, by_address = "printer" if model else kind_by_name(name), guess("", mac, set())
    if not kind:  # ports say most about a printer, a Mac or a Pi; a maker says more than ports about anything else
        kind = stored if stored in ("printer", "mac", "pi") or (by_address in ("unknown", "mobile") and stored in KINDS and stored != "unknown") else by_address
    maker, exact = maker_in(model or name) or maker_of(mac) or maker, type_by_name(name)
    words, suggested, steps, _ = KINDS[kind]
    return {"name": name or stand_in(kind, maker, mac, address), "named": bool(name), "model": model, "kind": kind, "kind_words": words, "steps": steps,
            "suggested": exact if kind == "network" and exact else suggested, "maker": maker, "group": group_of(kind, maker), "private": made_up(mac)}


def check_networks(given) -> list[str]:
    """Check the networks typed in, e.g. 192.168.1.0/24, or raise ValueError saying what to type."""
    parts = re.split(r"[\s,;]+", given.strip()) if isinstance(given, str) else [str(g).strip() for g in given] if isinstance(given, list) else []
    networks, total = [], 0
    for part in filter(None, parts):
        try:
            network = ipaddress.ip_network(part if "/" in part else f"{part}/24", strict=False)
        except ValueError:
            raise ValueError(f"'{part}' isn't a network. Use one like 192.168.1.0/24.") from None
        if network.version != 4 or not network.is_private or network.is_loopback or network.is_link_local:
            raise ValueError(f"{network} isn't a private network, so it can't be scanned. Office networks start with "
                             "192.168, 10, or 172.16 to 172.31.")
        if str(network) not in networks:
            networks.append(str(network))
            total += network.num_addresses
    if not networks:
        raise ValueError("Type the network to scan, e.g. 192.168.1.0/24.")
    if total > MAX_ADDRESSES:
        raise ValueError(f"That's {total} addresses. Scan up to {MAX_ADDRESSES} at a time: sixteen networks ending in /24.")
    return networks


# ------------------------------------------------------------------ knocking
async def _ping(address: str) -> bool:
    """True if it answers a ping."""
    if not shutil.which("ping"):
        return False
    process = await asyncio.create_subprocess_exec("ping", "-c", "1", "-W", "1", address,
                                                   stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        return await asyncio.wait_for(process.wait(), timeout=3) == 0
    except asyncio.TimeoutError:
        process.kill()
        return False


async def _port(address: str, port: int) -> bool | None:
    """True if the port is open, False if something is there but it's closed, None for no answer at all."""
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(address, port), timeout=1)
    except ConnectionRefusedError:
        return False
    except (OSError, asyncio.TimeoutError):
        return None
    writer.close()
    return True


# Two signs of life that aren't open ports, kept in the same set as the ports.
PINGED = -1    # it replied to a ping
REFUSED = 0    # nothing was open, but it turned us away


async def knock(address: str) -> set[int] | None:
    """The signs of life at this address (open ports, PINGED, REFUSED), or None if nobody's there."""
    pinged, *answers = await asyncio.gather(_ping(address), *(_port(address, port) for port in PORTS))
    if not pinged and all(answer is None for answer in answers):
        return None
    signs = {port for port, answer in zip(PORTS, answers) if answer} | ({PINGED} if pinged else set())
    return signs or {REFUSED}


async def ask_printer(address: str) -> str:
    """The make and model of the printer at an address, e.g. "Brother HL-L2350DW". "" if it won't say."""
    try:
        async with httpx.AsyncClient(verify=False, timeout=6) as client:  # printers make their own certificates
            return (await asyncio.wait_for(ipp.ask(client, address), timeout=12)).model
    except (ipp.NotAPrinter, asyncio.TimeoutError):
        return ""


def _look_up(address: str) -> str:
    """The name your network's name server gives an address, or ""."""
    try:
        name = socket.gethostbyaddr(address)[0]
    except OSError:
        return ""
    return "" if name == address else name[:80]


def arp_table(path: str = "/proc/net/arp") -> list[dict]:
    """The hardware addresses this machine has seen (Linux only; inside Docker it's nearly empty)."""
    try:
        lines = Path(path).read_text(encoding="ascii", errors="ignore").splitlines()[1:]
    except OSError:
        return []
    return [{"ip": parts[0], "mac": parts[3]} for parts in (line.split() for line in lines) if len(parts) >= 6 and parts[2] != "0x0"]


# ------------------------------------------------------------------ the list
class NetworkScan:
    """Everything the scans have found, and what's been ignored."""

    FIELDS = ("address", "mac", "name", "maker", "kind", "first_seen", "last_seen", "ignored")

    def __init__(self, db: sqlite3.Connection, get_settings, knocker=knock, namer=_look_up, printers=ask_printer):
        """`get_settings()` gives {"auto", "networks"...}. Tests swap in their own `knocker`, `namer` and `printers`."""
        self.db, self.get_settings, self.knocker, self.namer, self.printers = db, get_settings, knocker, namer, printers
        db.execute("CREATE TABLE IF NOT EXISTS found (address TEXT PRIMARY KEY, mac TEXT, name TEXT, maker TEXT, kind TEXT, "
                   "first_seen REAL, last_seen REAL, ignored INTEGER)")
        db.execute("CREATE TABLE IF NOT EXISTS found_models (address TEXT PRIMARY KEY, model TEXT)")  # what a printer called itself
        db.commit()
        self.macs: dict[str, str] = {}       # address -> hardware address, from agents, UniFi and this machine
        self.names: dict[str, str] = {}      # address -> a name from UniFi
        self.models: dict[str, str] = dict(db.execute("SELECT address, model FROM found_models"))  # address -> the make and model a printer gave
        self.unifi_at: dict[str, str] = {}   # hardware address -> the address UniFi says it has now
        self.answered: set[str] = set()      # every address that answered the last scan
        self.unifi_networks: dict[str, str] = {}  # UniFi's own list of networks: "192.168.2.0/24" -> its name there
        self.progress: tuple[int, int] | None = None  # (addresses done, addresses in all) while scanning
        # After a restart, the newest thing found says when the last scan was.
        self.last_scan: float | None = db.execute("SELECT MAX(last_seen) FROM found").fetchone()[0]
        self.problem = ""
        # Looking up a name can take seconds when nothing answers, so these have helpers of their
        # own. Sharing everyone else's would leave people waiting to sign in until a scan was over.
        self.helpers = ThreadPoolExecutor(16, thread_name_prefix="names")

    def learn(self, neighbours, limit: int = 2000, unifi: bool = False) -> None:
        """Remember hardware addresses (and names) from an agent's report, or from UniFi, which also knows who has which address now."""
        for item in (neighbours if isinstance(neighbours, list) else [])[:limit]:
            if not isinstance(item, dict):
                continue
            mac, address = tidy_mac(item.get("mac")), str(item.get("ip") or "")
            try:
                if not mac or not ipaddress.ip_address(address).is_private:
                    continue
            except ValueError:
                continue
            if address not in self.macs and len(self.macs) >= MOST_KNOWN:
                continue
            self.macs[address] = mac
            if unifi:
                self.unifi_at[mac] = address
            if name := real_name(item.get("name"), mac):
                self.names[address] = name[:80]

    async def scan(self, now: float | None = None) -> int:
        """Look at every address on the chosen networks. Returns how many answered."""
        if self.progress:
            return 0  # one at a time
        networks = self.get_settings()["networks"]
        addresses = [str(ip) for network in networks for ip in ipaddress.ip_network(network).hosts()]
        self.progress = (0, len(addresses))
        everyone: list[tuple[str, set[int], str]] = []  # (address, open ports, name) of all that answered
        try:
            for start in range(0, len(addresses), AT_ONCE):
                batch = addresses[start:start + AT_ONCE]
                results = await asyncio.gather(*(self.knocker(address) for address in batch))
                here = [(address, ports) for address, ports in zip(batch, results) if ports is not None]
                loop = asyncio.get_running_loop()
                names = await asyncio.gather(*(loop.run_in_executor(self.helpers, self.namer, address) for address, _ in here))
                everyone += [(address, ports, name) for (address, ports), name in zip(here, names)]
                self.progress = (min(start + AT_ONCE, len(addresses)), len(addresses))
            self.learn(arp_table())
            self.last_scan = now or time.time()
            self.problem = "" if everyone else "Nothing answered. Check the network is right for where Box Beacon runs."
            # Some firewalls answer on behalf of every address, used or not. Then most of the network
            # looks the same, and that look proves nothing: only believe a ping, or something different.
            # A firewall that's too busy can give a few different answers, so if nearly every address
            # "answered", any look that lots of them share is dropped too.
            looks = Counter(frozenset(signs) for _, signs, _ in everyone if PINGED not in signs)
            crowded = looks.total() > max(8, len(addresses) * 0.8)
            empty_talk = {look for look, times in looks.items()
                          if times > max(8, len(addresses) // 2) or (crowded and times > max(8, len(addresses) // 20))}
            if empty_talk:
                everyone = [found for found in everyone if found[1] not in empty_talk]
                self.problem = ("Something on this network, probably a firewall, answers for every address. "
                                "Only devices that stand out, or reply to a ping, are listed.")
            self.answered = {address for address, _, _ in everyone}
            for address, ports, name in everyone:
                self._found(address, name, ports, self.last_scan)
            printers = [address for address, ports, _ in everyone if ports & set(PRINTER_PORTS)]
            for address, model in zip(printers, await asyncio.gather(*map(self.printers, printers))):
                if model:
                    self.models[address] = model
                    self.db.execute("INSERT OR REPLACE INTO found_models VALUES (?, ?)", (address, model))
            self.db.execute("DELETE FROM found WHERE last_seen < ? AND ignored = 0", (self.last_scan - KEEP_DAYS * 86400,))
            self.db.execute("DELETE FROM found_models WHERE address NOT IN (SELECT address FROM found)")
            self.db.commit()
        finally:
            self.progress = None
        return len(everyone)

    def _found(self, address: str, name: str, ports: set[int], now: float) -> None:
        """Add something that answered to the list, or bring what's known about it up to date."""
        mac, name = self.macs.get(address, ""), self.names.get(address) or name
        old = self.db.execute("SELECT mac, name, first_seen, ignored FROM found WHERE address = ?", (address,)).fetchone()
        # A different hardware address means a different device has been given this address: start again.
        same = old and not (old[0] and mac and old[0] != mac)
        if same:
            mac, name = mac or old[0], name or old[1]
        self.db.execute("INSERT OR REPLACE INTO found VALUES (?,?,?,?,?,?,?,?)",
                        (address, mac, name, maker_of(mac), guess(name, mac, ports), old[2] if same else now, now, old[3] if same else 0))

    def ignore(self, address: str, ignored: bool) -> None:
        """Hide something you know about and don't want to watch, or bring it back."""
        if not self.db.execute("UPDATE found SET ignored = ? WHERE address = ?", (int(ignored), address)).rowcount:
            raise KeyError(address)
        self.db.commit()

    def is_ignored(self, mac: str) -> bool:
        """True if something with this hardware address is on the ignored list: somebody knows what it is."""
        return bool(self.db.execute("SELECT 1 FROM found WHERE mac = ? AND ignored = 1 LIMIT 1", (mac,)).fetchone())

    def without_mac(self) -> list[dict]:
        """What answered the last scan without anyone knowing its hardware address, for app/arrivals.py. It can only be told by its address."""
        rows = self.db.execute("SELECT address, name, maker, kind FROM found WHERE mac = '' AND last_seen >= ?", (self.last_scan or 0,)) if self.answered else []
        return [{"mac": "", "address": address, "where": "", **{part: known[part] for part in ("name", "named", "maker")}, "type": known["suggested"]}
                for address, name, maker, kind in rows if address not in self.macs for known in [about(name, "", address, kind, self.models.get(address, ""), maker)]]

    def where_now(self, mac: str, address: str) -> str:
        """The address something has now, going by its hardware address. The one it had, if it hasn't moved or nobody can say."""
        if mac in self.unifi_at:
            return self.unifi_at[mac]
        if address in self.answered:
            return address
        others = [other for other in self.answered if self.macs.get(other) == mac]
        return others[0] if len(others) == 1 else address

    def learn_networks(self, networks: list[dict]) -> None:
        """Remember UniFi's own list of networks, [{"network": "192.168.2.1/24", "name": "Cameras"}]. Only private ones small enough to scan."""
        for item in networks:
            try:
                network = ipaddress.ip_network(str(item.get("network")), strict=False)
            except ValueError:
                continue
            if network.version == 4 and network.is_private and network.num_addresses <= MAX_ADDRESSES:
                self.unifi_networks[str(network)] = str(item.get("name") or "")[:60]

    def not_scanned(self) -> list[dict]:
        """Networks UniFi knows about that aren't being looked at: [{"network": "192.168.2.0/24", "name": "Cameras", "count": 14}]."""
        chosen = [ipaddress.ip_network(network) for network in self.get_settings()["networks"]]
        listed = {ipaddress.ip_network(network): name for network, name in self.unifi_networks.items()}
        found: Counter = Counter({network: 0 for network in listed})
        for address in map(ipaddress.ip_address, self.unifi_at.values()):
            if address.version == 4:
                found[next((network for network in listed if address in network), ipaddress.ip_network(f"{address}/24", strict=False))] += 1
        return [{"network": str(network), "name": listed.get(network, ""), "count": count} for network, count in sorted(found.items())
                if count and not any(network.subnet_of(one) for one in chosen)]

    def view(self, known_addresses: set[str], known_macs: set[str], known_names: set[str] = frozenset()) -> dict:
        """What the New devices screen shows: everything found that isn't already watched. `known_names` are in small letters."""
        new, ignored, boxes = [], [], []
        for row in self.db.execute(f"SELECT {', '.join(self.FIELDS)} FROM found ORDER BY first_seen DESC, address"):
            item = dict(zip(self.FIELDS, row))
            address, now_there = item["address"], self.macs.get(item["address"], "")
            item["mac"] = item["mac"] or now_there
            if address in known_addresses or (item["mac"] and item["mac"] in known_macs):
                continue
            name = self.names.get(address) if now_there == item["mac"] else ""  # not the name of whatever has this address now
            item.update(about(name or item["name"], item["mac"], address, item["kind"], self.models.get(address, ""), item["maker"]), also=[])
            if item["kind"] == "storage":
                # A NAS often has several network sockets, each with an address of its own. They're one thing, so they're one line.
                plain = without_tail(item["name"], item["mac"])
                if (item["named"] and plain.casefold() in known_names) or any(same_box(item["mac"], mac) for mac in known_macs):
                    continue
                first = next((box for box in boxes if same_box(box["mac"], item["mac"]) or (item["named"] and box["name"].casefold() == plain.casefold())), None)
                if first:
                    first["also"].append(address)
                    continue
                item["name"] = plain if item["named"] else item["name"]
                boxes.append(item)
            (ignored if item["ignored"] else new).append(item)
        return {"new": new, "ignored": ignored, "last_scan": self.last_scan, "progress": self.progress, "problem": self.problem,
                "not_scanned": self.not_scanned(), **self.get_settings()}
