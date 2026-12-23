"""
Device types and areas: which list each device goes in.

What it does:
    Every device gets a *type* (Switch, Storage, Computer...) and each type
    belongs to one of five *areas* (Network, Hardware, Internet, Software,
    Other). The menu shows the areas, and the types in an area slide open
    under it.

    A device is sorted in this order, first match wins:
      1. a type you chose for that device in Settings → Device types;
      2. one of your own rules ("name contains cam" → Camera);
      3. Box Beacon's own knowledge: where the device came from (a QNAP is
         Storage, Home Assistant is Smart home) or the built-in list of makers
         and models below. Some of these are only best guesses: those devices
         show under "Needs a type" until you confirm them.

What uses it: app/main.py (for /api/state and the Device types settings).
What it needs: app/models.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Device

# The five areas, in the menu's order: key -> (name, picture).
AREAS: dict[str, tuple[str, str]] = {
    "network": ("Network", "router"),
    "hardware": ("Hardware", "computer"),
    "internet": ("Internet", "internet"),
    "software": ("Software", "apps"),
    "other": ("Other", "other"),
}

# Every type, in the menu's order within its area: key -> (name, area, picture).
TYPES: dict[str, tuple[str, str, str]] = {
    "router": ("Routers", "network", "router"),
    "firewall": ("Firewalls", "network", "firewall"),
    "switch": ("Switches", "network", "switch"),
    "wifi": ("Wi-Fi", "network", "wifi"),
    "storage": ("Storage", "hardware", "storage"),
    "computer": ("Computers", "hardware", "computer"),
    "server": ("Servers", "hardware", "server"),
    "camera": ("Cameras", "hardware", "camera"),
    "recorder": ("Recorders", "hardware", "recorder"),
    "ups": ("UPS", "hardware", "ups"),
    "mobile": ("Mobiles", "hardware", "mobile"),
    "phone": ("Desk phones", "hardware", "phone"),
    "printer": ("Printers", "hardware", "printer"),
    "connection": ("Connection", "internet", "internet"),
    "website": ("Websites", "internet", "web"),
    "automation": ("Automation", "software", "building"),
    "app": ("Apps", "software", "apps"),
    "backup": ("Backups", "software", "backup"),
    "other": ("Other", "other", "other"),
}

# Types that people switch off, put to sleep or take home. When one of these stops
# answering it shows as grey "Offline". Anything else is expected to be on all the
# time, so when it stops answering it's a fault: flashing red "Down".
COMES_AND_GOES = {"computer", "mobile"}

# What your own rules can look at.
RULE_FIELDS = {"name_contains": "Name contains", "address_starts": "Address starts with"}
MAX_RULES = 100


@dataclass
class Sorted:
    """Where a device was put, and why."""

    type: str
    how: str          # in words, for the Settings page
    sure: bool        # False = a best guess, listed under "Needs a type"


# The built-in list of makers and models. Each entry: what it covers (for the
# Settings page), examples, the type, how it's recognised, a pattern matched
# against the device's name, model and type, and whether a match is certain.
# Model patterns are certain; patterns on a name someone typed are only guesses.
CATALOGUE: list[dict] = [
    {"maker": "Ubiquiti UniFi", "examples": "Dream Machine, Cloud Gateway, Express", "type": "firewall", "how": "UniFi model",
     "pattern": r"\b(udm|ucg|uxg|udr|usg|ux|gateway|dream machine|cloud gateway|dream router)\b", "sure": True},
    {"maker": "Ubiquiti UniFi", "examples": "USW and Flex switches", "type": "switch", "how": "UniFi model",
     "pattern": r"\b(usw\w*|us-\w+|switch|flex mini|aggregation)\b", "sure": True},
    {"maker": "Ubiquiti UniFi", "examples": "U6, U7, nanoHD, In-Wall access points", "type": "wifi", "how": "UniFi model",
     "pattern": r"\b(u6\w*|u7\w*|uap\w*|ual\w*|uac\w*|unanohd|nanohd|uwb\w*|access point|in-wall|mesh)\b", "sure": True},
    {"maker": "TP-Link Omada, Netgear, Cisco", "examples": "Switches", "type": "switch", "how": "Name",
     "pattern": r"\b(switch|sg\d+|gs\d+|catalyst)\b", "sure": False},
    {"maker": "Any", "examples": "Internet, broadband and WAN checks", "type": "connection", "how": "Name",
     "pattern": r"\b(internet|broadband|wan|isp|fibre|fiber|starlink|4g|5g)\b", "sure": False},
    {"maker": "Any", "examples": "Access points and mesh", "type": "wifi", "how": "Name",
     "pattern": r"\b(ap|wifi|wi-fi|mesh|eap\d*|orbi|deco)\b", "sure": False},
    {"maker": "Any", "examples": "Routers", "type": "router", "how": "Name",
     "pattern": r"\b(router|hub|bt hub|virgin|sky ?hub|fritz\w*)\b", "sure": False},
    {"maker": "Any", "examples": "Firewalls", "type": "firewall", "how": "Name",
     "pattern": r"\b(firewall|pfsense|opnsense|fortigate|sophos|watchguard)\b", "sure": False},
    {"maker": "QNAP, Synology, Asustor, TrueNAS", "examples": "Any NAS", "type": "storage", "how": "Connection type or name",
     "pattern": r"\b(nas\d*|qnap|synology|asustor|truenas|unraid)\b", "sure": False},
    {"maker": "Hikvision, Annke, Reolink, Dahua", "examples": "NVRs and DVRs", "type": "recorder", "how": "Name",
     "pattern": r"\b(nvr|dvr|recorder)\b", "sure": False},
    {"maker": "Hikvision, Annke, Reolink, Ring", "examples": "Cameras and doorbells", "type": "camera", "how": "Name",
     "pattern": r"\b(\w*cams?|cameras?|doorbell|ipc)\b", "sure": False},
    {"maker": "APC, Eaton, CyberPower, Victron", "examples": "UPS and battery backup", "type": "ups", "how": "Name",
     "pattern": r"\b(ups|apc|eaton|cyberpower|victron|cerbo)\b", "sure": False},
    {"maker": "Apple, Samsung, Google", "examples": "iPhones, iPads, Android phones and tablets", "type": "mobile", "how": "Name",
     "pattern": r"\b(iphone|ipad|ipod|ios|android|galaxy|pixel|tablet|mobile)\b", "sure": False},
    {"maker": "Any", "examples": "PCs, laptops, Macs and workstations", "type": "computer", "how": "Name",
     "pattern": r"\b(pc|laptop|desktop|workstation|notebook|macbook|imac|surface|thinkpad)\b", "sure": False},
    {"maker": "Yealink, Poly, Grandstream", "examples": "Desk phones", "type": "phone", "how": "Name",
     "pattern": r"\b(phone|yealink|poly|grandstream|voip|sip)\b", "sure": False},
    {"maker": "HP, Brother, Canon, Epson", "examples": "Printers", "type": "printer", "how": "Name",
     "pattern": r"\b(printer|brother|epson|canon|laserjet|officejet|hp)\b", "sure": False},
    {"maker": "Any", "examples": "DNS, VPN and other services", "type": "app", "how": "Name",
     "pattern": r"\b(dns|pi-?hole|adguard|vpn|plex|jellyfin|docker|mail)\b", "sure": False},
    {"maker": "Any", "examples": "Backups", "type": "backup", "how": "Name",
     "pattern": r"\b(backup|veeam|borg|restic)\b", "sure": False},
    {"maker": "Home Assistant, Hue, Hive", "examples": "Hubs and bridges", "type": "automation", "how": "Connection type or name",
     "pattern": r"\b(home assistant|hue|hive|zigbee|z-wave|lightwave|node-red)\b", "sure": False},
    {"maker": "Any", "examples": "Servers and virtual machine hosts", "type": "server", "how": "Name",
     "pattern": r"\b(\w*server|srv\d*|dc\d+|esxi|proxmox|hyper-v|raspberry|pi ?\d*)\b", "sure": False},
]
_COMPILED = [(re.compile(entry["pattern"], re.IGNORECASE), entry) for entry in CATALOGUE]


def address_of(device: Device) -> str:
    """The device's address, for "Address starts with" rules: its IP, host or web address."""
    for key in ("IP", "Address", "URL"):
        if device.info.get(key):
            return str(device.info[key]).removeprefix("http://").removeprefix("https://")
    return ""


def matches(rule: dict, device: Device) -> bool:
    """True when one of your own rules applies to this device."""
    value = str(rule.get("value", "")).casefold()
    if not value:
        return False
    if rule.get("field") == "name_contains":
        return value in device.name.casefold()
    if rule.get("field") == "address_starts":
        return address_of(device).casefold().startswith(value)
    return False


def known_type(device: Device) -> Sorted | None:
    """What Box Beacon knows for certain from where the device came from."""
    ident = device.id
    if ident.endswith(":internet"):
        return Sorted("connection", "UniFi internet health", True)
    if ident.endswith(":site"):
        return Sorted("app", "UniFi Network application", True)
    if ident.startswith("switch:"):
        return Sorted("switch", "It answers questions as a switch", True)
    if ident.startswith("told:"):
        return Sorted("switch", "You added it as a switch", True)
    category = device.category
    if category == "qnap":
        return Sorted("storage", "QNAP connection", True)
    if category == "homeassistant":
        return Sorted("automation", "Home Assistant connection", True)
    if category == "pi":
        # A Pi is nearly always left on to do a job, so it counts as a server.
        return Sorted("server", "Raspberry Pi agent", True)
    if category == "windows":
        server = "server" in str(device.info.get("Windows", device.info.get("OS", ""))).casefold()
        return Sorted("server" if server else "computer", "Windows agent", True)
    if category == "mac":
        return Sorted("computer", "Mac agent", True)
    if category == "linux":
        return Sorted("server", "Linux agent", True)
    if device.info.get("URL"):
        return Sorted("website", "Web check", True)
    return None


def built_in(device: Device) -> Sorted:
    """Box Beacon's own guess: where it came from, else the maker and model list, else Other."""
    known = known_type(device)
    if known:
        return known
    text = " ".join([device.name, str(device.info.get("Model", "")), str(device.info.get("Type", ""))])
    unifi = device.source.startswith("unifi")
    for pattern, entry in _COMPILED:
        if pattern.search(text):
            # A UniFi model is certain; a match on a name someone typed is only a guess.
            sure = entry["sure"] and unifi
            return Sorted(entry["type"], entry["maker"] + (" model" if sure else ", by its name"), sure)
    if device.category == "network":
        return Sorted("switch" if unifi else "other", "UniFi device" if unifi else "Not recognised", False)
    return Sorted("other", "Not recognised", False)


def sort_device(device: Device, choices: dict) -> Sorted:
    """Which type this device is, using your choices first. `choices` is Settings' device_types."""
    chosen = (choices.get("assign") or {}).get(device.id)
    if chosen in TYPES:
        return Sorted(chosen, "You chose this", True)
    for rule in choices.get("rules") or []:
        if rule.get("type") in TYPES and matches(rule, device):
            return Sorted(rule["type"], f'Your rule: {RULE_FIELDS.get(rule["field"], "")} "{rule["value"]}"', True)
    return built_in(device)


def comes_and_goes(type_key: str) -> bool:
    """True for things people switch off (PCs, laptops, phones, tablets): not answering is normal, not a fault."""
    return type_key in COMES_AND_GOES


def area_of(type_key: str) -> str:
    return TYPES.get(type_key, TYPES["other"])[1]


# ------------------------------------------------------------------ short names for the bubbles
SHORT_MAX = 5
# Words kept whole in a short name, because people know them better than an initial.
KEEP_WHOLE = {"PC", "NAS", "AP", "UPS", "DNS", "TV", "NVR", "DVR", "HA", "PI", "VM", "CCTV", "WAN", "LAN",
              "DC", "SQL", "WIFI", "IOT", "POE", "VPN"}
SHORT_ALLOWED = re.compile(r"^[A-Z0-9 .-]{1,5}$")


def short_name(name: str) -> str:
    """Up to 5 characters for a device's bubble, made from its name.

    Short names are kept as they are ("NAS1"). Longer ones become the first
    letter of each word, keeping well-known words (PC, NAS, UPS...) and numbers
    whole: "Main office PC" -> "MO PC", "LabNAS 1" -> "LNAS1", "File server" -> "FS".
    """
    text = re.sub(r"[^A-Za-z0-9 ._-]", " ", str(name or "")).strip()
    if not text:
        return "?"
    if len(text) <= SHORT_MAX:
        return text.upper()
    # Split into words, and also where small letters meet capitals or digits: "LabNAS1" -> Lab NAS 1.
    parts: list[str] = []
    for word in re.split(r"[\s._-]+", text):
        parts += re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", word)
    groups: list[str] = []
    for part in parts:
        upper = part.upper()
        if upper in KEEP_WHOLE or part.isdigit():
            groups.append(upper)
        elif groups and not (groups[-1] in KEEP_WHOLE or groups[-1].isdigit()):
            groups[-1] += upper[0]  # initials run together: "Main office" -> "MO"
        else:
            groups.append(upper[0])
    spaced = " ".join(groups)
    if len(spaced) <= SHORT_MAX:
        return spaced
    joined = "".join(groups)
    if len(joined) <= SHORT_MAX:
        return joined
    # Too long: keep a number at the end if there is one, it's usually what tells devices apart.
    digits = re.search(r"\d+$", joined)
    tail = digits.group(0)[:SHORT_MAX - 1] if digits else ""
    return joined[:SHORT_MAX - len(tail)] + tail


def check_short(text: str) -> str:
    """Check a short name typed in Settings: 1 to 5 letters, digits, spaces, dots or dashes."""
    text = re.sub(r"\s+", " ", str(text or "")).strip().upper()
    if not SHORT_ALLOWED.match(text):
        raise ValueError("A short name is 1 to 5 letters or digits (spaces, dots and dashes are fine), e.g. MO PC.")
    return text
