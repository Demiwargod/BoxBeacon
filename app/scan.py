"""
Network scan: what's on your network that Box Beacon isn't watching yet.

What it does:
    Looks at every address on the networks you choose and lists the ones that
    answer, leaving out everything already watched. For each it works out:

      * a name, from your network's own name server or from UniFi;
      * the maker, from the first half of its hardware (MAC) address;
      * what it probably is (a Mac, a printer...), so the New devices screen
        can show the right steps to add it.

    It only knocks: a ping, then a try at a few common ports. Nothing is sent
    to them and nothing is changed. Only private addresses can be scanned, and
    nothing is scanned until an admin presses Scan now or turns on the hourly
    scan.

    Inside Docker, Box Beacon can't see hardware addresses for itself. The
    Python agents can: each one sends the list its machine has built up
    (app/main.py passes it to learn()). UniFi knows them too.

What uses it: app/main.py (the New devices screen).
What it needs: the database from app/store.py, and app/makers.txt.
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
from pathlib import Path

MAX_ADDRESSES = 1024       # a /22: plenty for an office, and still quick
AT_ONCE = 64               # addresses looked at together
KEEP_DAYS = 30             # forget something not seen for this long
SCAN_EVERY = 3600
MAC = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")
# Ports that give away what something is, or that are often open: Windows sharing, web pages,
# printers, remote desktop, an iPhone's sync port, and secure shell.
PORTS = (445, 80, 443, 9100, 3389, 62078, 22)

# What a device might be: key -> (words for the screen, the type to suggest, which steps to show).
KINDS = {
    "mac": ("Mac", "computer", "mac"),
    "windows": ("Windows PC", "computer", "windows"),
    "pi": ("Raspberry Pi", "server", "linux"),
    "linux": ("Linux machine", "server", "linux"),
    "mobile": ("Phone or tablet", "mobile", "watch"),
    "printer": ("Printer", "printer", "watch"),
    "camera": ("Camera or recorder", "camera", "watch"),
    "storage": ("NAS", "storage", "watch"),
    "network": ("Network kit", "switch", "watch"),
    "ups": ("UPS", "ups", "watch"),
    "phone": ("Desk phone", "phone", "watch"),
    "smart": ("Smart device", "automation", "watch"),
    "unknown": ("Not sure", "other", "watch"),
}
MAKER_KINDS = {
    "printer": ("Brother", "Canon", "Epson", "Kyocera", "Ricoh", "Xerox", "Lexmark", "Konica Minolta", "Zebra"),
    "camera": ("Hikvision", "Dahua", "Reolink", "Axis", "Ring", "Hanwha"),
    "storage": ("QNAP", "Synology"),
    "network": ("Ubiquiti", "TP-Link", "Netgear", "D-Link", "Zyxel", "DrayTek", "MikroTik", "Cisco", "Fortinet", "Sophos",
                "WatchGuard", "SonicWall", "Ruckus", "Juniper", "Linksys", "AVM Fritz", "eero", "Sky"),
    "ups": ("APC", "Eaton", "Victron"),
    "phone": ("Yealink", "Poly", "Grandstream", "Snom"),
    "smart": ("Espressif", "Tuya", "Shelly", "Philips Hue", "Sonos", "Nest", "ecobee", "Honeywell", "Somfy", "Tado", "Roku", "Bosch",
              "Amazon", "LG", "Nintendo"),
    "windows": ("Dell", "Lenovo", "Microsoft", "Acer", "MSI"),
    "pi": ("Raspberry Pi",),
}
NAME_KINDS = (  # what a name gives away; the first match wins
    ("mobile", r"iphone|ipad|android|galaxy|pixel-|oneplus|redmi"), ("mac", r"macbook|imac|mac-?mini|macstudio|\bmac\b"),
    ("windows", r"^(desktop|laptop|win|pc)-|-(pc|laptop)$|surface"), ("pi", r"raspberry|^pi\d*$|^rpi"),
    ("printer", r"printer|laserjet|officejet|^brw|^brn|epson|npi[0-9a-f]{6}"), ("camera", r"\bcam|camera|nvr|dvr|ipc"),
    ("storage", r"nas\b|qnap|synology|diskstation"), ("network", r"switch|router|gateway|access-?point|unifi"),
    ("smart", r"^esp[_-]|shelly|tasmota|hue|echo|sonos|chromecast|\btv\b|bridge|thermostat"), ("linux", r"ubuntu|debian|proxmox|server|srv"))


def _load_makers() -> dict[str, str]:
    """Read makers.txt: the first 6 characters of a hardware address -> the maker."""
    makers = {}
    for line in (Path(__file__).parent / "makers.txt").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            name, _, starts = line.partition(": ")
            makers.update(dict.fromkeys(starts.split(), name))
    return makers


MAKERS = _load_makers()


def tidy_mac(text) -> str:
    """A hardware address in one form, aa:bb:cc:dd:ee:ff, or "" if it isn't a usable one."""
    digits = re.sub(r"[^0-9a-f]", "", str(text or "").lower())
    mac = ":".join(digits[i:i + 2] for i in range(0, 12, 2)) if len(digits) == 12 else ""
    return mac if MAC.match(mac) and mac not in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff") else ""


def made_up(mac: str) -> bool:
    """True for a random address, which phones and tablets use so they can't be followed about."""
    return bool(mac) and mac[1] in "26ae"


def maker_of(mac: str) -> str:
    """The company that made it, or "" when it isn't known or the address is a random one."""
    return "" if not mac or made_up(mac) else MAKERS.get(mac.replace(":", "")[:6], "")


def guess(name: str, mac: str, ports: set[int]) -> str:
    """What it probably is: a key of KINDS."""
    plain = str(name or "").split(".")[0].lower()
    for kind, pattern in NAME_KINDS:
        if re.search(pattern, plain):
            return kind
    if 62078 in ports:
        return "mobile"
    if 9100 in ports:
        return "printer"
    maker = maker_of(mac)
    for kind, names in MAKER_KINDS.items():
        if maker in names:
            return kind
    if 3389 in ports or 445 in ports:
        return "windows"
    if maker == "Apple":
        return "mac" if 22 in ports or 445 in ports else "mobile"
    if made_up(mac):
        return "mobile"
    return "linux" if 22 in ports else "unknown"


def check_networks(given) -> list[str]:
    """Check the networks typed in, e.g. 192.168.1.0/24, or raise ValueError saying what to type."""
    parts = re.split(r"[\s,;]+", given.strip()) if isinstance(given, str) else [str(g).strip() for g in given or []]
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
        raise ValueError(f"That's {total} addresses. Scan up to {MAX_ADDRESSES} at a time, e.g. four networks ending in /24.")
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

    def __init__(self, db: sqlite3.Connection, get_settings, knocker=knock, namer=_look_up):
        """`get_settings()` gives {"auto", "networks"}. Tests swap in their own `knocker` and `namer`."""
        self.db, self.get_settings, self.knocker, self.namer = db, get_settings, knocker, namer
        db.execute("CREATE TABLE IF NOT EXISTS found (address TEXT PRIMARY KEY, mac TEXT, name TEXT, maker TEXT, kind TEXT, "
                   "first_seen REAL, last_seen REAL, ignored INTEGER)")
        db.commit()
        self.macs: dict[str, str] = {}       # address -> hardware address, from agents, UniFi and this machine
        self.names: dict[str, str] = {}      # address -> a name from UniFi
        self.progress: tuple[int, int] | None = None  # (addresses done, addresses in all) while scanning
        # After a restart, the newest thing found says when the last scan was.
        self.last_scan: float | None = db.execute("SELECT MAX(last_seen) FROM found").fetchone()[0]
        self.problem = ""
        # Looking up a name can take seconds when nothing answers, so these have helpers of their
        # own. Sharing everyone else's would leave people waiting to sign in until a scan was over.
        self.helpers = ThreadPoolExecutor(16, thread_name_prefix="names")

    def learn(self, neighbours, limit: int = 2000) -> None:
        """Remember hardware addresses (and names) from an agent's report or UniFi."""
        for item in (neighbours if isinstance(neighbours, list) else [])[:limit]:
            if not isinstance(item, dict):
                continue
            mac, address = tidy_mac(item.get("mac")), str(item.get("ip") or "")
            try:
                if not mac or not ipaddress.ip_address(address).is_private:
                    continue
            except ValueError:
                continue
            self.macs[address] = mac
            if item.get("name"):
                self.names[address] = str(item["name"])[:80]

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
            for address, ports, name in everyone:
                self._found(address, name, ports, self.last_scan)
            self.db.execute("DELETE FROM found WHERE last_seen < ? AND ignored = 0", (self.last_scan - KEEP_DAYS * 86400,))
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

    def view(self, known_addresses: set[str], known_macs: set[str]) -> dict:
        """What the New devices screen shows: everything found that isn't already watched."""
        new, ignored = [], []
        for row in self.db.execute(f"SELECT {', '.join(self.FIELDS)} FROM found ORDER BY first_seen DESC, address"):
            item = dict(zip(self.FIELDS, row))
            if item["address"] in known_addresses or (item["mac"] and item["mac"] in known_macs):
                continue
            words, suggested, steps = KINDS.get(item["kind"], KINDS["unknown"])
            item.update(kind_words=words, suggested=suggested, steps=steps, private=made_up(item["mac"]))
            (ignored if item["ignored"] else new).append(item)
        return {"new": new, "ignored": ignored, "last_scan": self.last_scan, "progress": self.progress, "problem": self.problem,
                **self.get_settings()}
