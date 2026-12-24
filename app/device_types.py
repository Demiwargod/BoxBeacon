"""
Device types and areas: which list each device goes in.

What it does:
    Every device gets a *type* (Switch, Storage, Smart plug...) and each type
    belongs to one of the *areas* (Network, Hardware, IoT...). The menu shows
    the areas, and the types in an area slide open under it.

    A device is sorted in this order, first match wins:
      1. a type you chose for that device in Settings → Device types;
      2. one of your own rules ("name contains cam" → Camera);
      3. Box Beacon's own knowledge: where the device came from (a QNAP is
         Storage, Home Assistant is Automation) or the makers and models in
         app/catalogue.py. Some of these are only best guesses: those devices
         show under "Needs a type" until you confirm them.

What uses it: app/main.py (for /api/state and the Device types settings).
What it needs: app/models.py and app/catalogue.py.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from .catalogue import look_up, maker_in
from .models import Device
from .printers_3d import which

# The areas, in the menu's order: key -> (name, picture).
AREAS: dict[str, tuple[str, str]] = {
    "network": ("Network", "router"),
    "hardware": ("Hardware", "computer"),
    "phones": ("Phones and tablets", "mobile"),
    "cctv": ("CCTV", "camera"),
    "iot": ("IoT", "smart"),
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
    "printer": ("Printers", "hardware", "printer"),
    "printer3d": ("3D printers", "hardware", "printer3d"),
    "ups": ("UPS", "hardware", "ups"),
    "mobile": ("Phones", "phones", "mobile"),
    "tablet": ("Tablets", "phones", "tablet"),
    "phone": ("Desk phones", "phones", "phone"),
    "camera": ("Cameras", "cctv", "camera"),
    "recorder": ("Recorders", "cctv", "recorder"),
    "plug": ("Smart plugs", "iot", "plug"),
    "smartswitch": ("Smart switches", "iot", "smartswitch"),
    "light": ("Lights", "iot", "light"),
    "doorbell": ("Doorbells", "iot", "doorbell"),
    "alarm": ("Alarms", "iot", "alarm"),
    "heating": ("Heating", "iot", "heating"),
    "energy": ("Energy", "iot", "energy"),
    "speaker": ("Speakers", "iot", "speaker"),
    "tv": ("TVs and screens", "iot", "tv"),
    "hub": ("Smart hubs", "iot", "hub"),
    "appliance": ("Appliances", "iot", "appliance"),
    "smart": ("Other smart devices", "iot", "smart"),
    "connection": ("Connection", "internet", "internet"),
    "website": ("Websites", "internet", "web"),
    "automation": ("Automation", "software", "building"),
    "app": ("Apps", "software", "apps"),
    "backup": ("Backups", "software", "backup"),
    "other": ("Other", "other", "other"),
}

# Types that people switch off, put to sleep or take home, and smart devices that lose
# the Wi-Fi now and then. When one of these stops answering it shows as grey "Offline".
# Anything else is expected to be on all the time, an alarm panel or a camera most of
# all, so when it stops answering it's a fault: flashing red "Down".
COMES_AND_GOES = {"computer", "mobile", "tablet", "printer3d", "plug", "smartswitch", "light", "doorbell", "speaker", "tv", "appliance", "smart"}

# What your own rules can look at.
RULE_FIELDS = {"name_contains": "Name contains", "address_starts": "Address starts with"}
MAX_RULES = 100


@dataclass
class Sorted:
    """Where a device was put, and why."""

    type: str
    how: str          # in words, for the Settings page
    sure: bool        # False = a best guess, listed under "Needs a type"


# Endings of names that only exist on your own network.
ON_SITE = (".local", ".lan", ".home", ".internal", ".home.arpa", ".localdomain")


def on_your_network(host: str) -> bool:
    """True for an address on your own network: a private one, or a name only your network knows."""
    try:
        return ipaddress.ip_address(host.strip("[]")).is_private
    except ValueError:
        return bool(host) and ("." not in host or host.casefold().endswith(ON_SITE))


def host_in(address: str) -> str:
    """The name or IP address in a web address, or "" when nobody could make sense of it. An agent someone wrote can say anything."""
    try:
        return urlsplit(str(address)).hostname or ""
    except ValueError:
        return ""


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
        return Sorted("connection", "It's the internet connection", True)
    if ident.startswith("ups:"):
        return Sorted("ups", "It answers as a UPS", True)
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
        # A page on your own network belongs to a program on one of your machines: it isn't out on the web.
        here = on_your_network(host_in(device.info["URL"]))
        return Sorted("app", "Web page on your own network", True) if here else Sorted("website", "Web check", True)
    return None


def built_in(device: Device) -> Sorted:
    """Box Beacon's own guess: where it came from, else the maker and model list, else Other."""
    known = known_type(device)
    if known:
        return known
    unifi = device.source.startswith("unifi")
    entry = look_up(" ".join([device.name, str(device.info.get("Model", "")), str(device.info.get("Type", ""))]).strip(), unifi)
    if entry:
        # A UniFi model is certain; a match on a name someone typed is only a guess.
        by = entry["maker"] if len(entry["maker"]) < 60 else "3D printers"
        return Sorted(entry["type"], by + (" model" if entry["sure"] else ", by its name"), entry["sure"])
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
    """The area a type belongs to."""
    return TYPES.get(type_key, TYPES["other"])[1]


def maker_and_model(device: Device, type_key: str, chosen: str = "", hardware_maker: str = "") -> tuple[str, str]:
    """Who made a device and which model it is, as far as anyone knows: ("Creality", "Creality K1C").

    `chosen` is the model a person picked from the list of 3D printers, and
    `hardware_maker` is who its hardware address belongs to. A name says more
    than an address: plenty of smart plugs have another company's Wi-Fi chip.
    """
    model = str(device.info.get("Model") or "")
    if type_key == "printer3d":
        model = chosen or model or which(device.name)
    return str(device.info.get("Make") or "") or maker_in(model or device.name) or maker_in(device.name) or hardware_maker, model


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
