"""
The catalogue: makers and models Box Beacon knows, and which list each one goes in.

What it does:
    Things on a network nearly always have a name that gives them away:
    "Meross Smart Plug 0a:11", "SonosZP", "Texecom Alarm". Each line here is
    one clue: who made it, some examples, the type it goes in, and what its
    name looks like. The first line that fits wins, so the exact ones come
    before the general ones: a "smart switch" is a light switch, and only what's
    left over with "switch" in its name is a network switch.

    UniFi's own model names are certain. Anything else is a best guess that a
    person can confirm or change in Settings → Device types, where this list is
    shown.

What uses it: app/device_types.py (sorting what's watched) and app/scan.py
(what something in New devices probably is, and grouping it by maker).
What it needs: app/printers_3d.py, for 3D printers.
"""

from __future__ import annotations

import re
from functools import lru_cache

from .printers_3d import MAKES, is_one, which

ANY = "Any"

# UniFi says exactly which model something is, so these are certain.
UNIFI = [
    ("Ubiquiti UniFi", "Dream Machine, Cloud Gateway, Express", "firewall", r"\b(udm|ucg|uxg|udr|usg|ux|gateway|dream machine|cloud gateway|dream router)\b"),
    ("Ubiquiti UniFi", "USW and Flex switches", "switch", r"\b(usw\w*|us-\w+|switch|flex mini|aggregation)\b"),
    ("Ubiquiti UniFi", "U6, U7, nanoHD, In-Wall access points", "wifi", r"\b(u6\w*|u7\w*|uap\w*|ual\w*|uac\w*|unanohd|nanohd|uwb\w*|access point|in-wall|mesh)\b"),
]

# Everything else goes by name: (maker, examples, type, what the name looks like).
# Names are looked at in small letters, both as they are and with a space for every _ - and dot.
BY_NAME = [
    # Computers first: "Kitchen light PC" is a PC.
    (ANY, "PCs, laptops, Macs and workstations", "computer", r"\b(pc|laptop|desktop|computer|workstation|notebook|macbook|imac|mac ?mini|mac ?studio|surface|thinkpad)\b"),
    ("Home Assistant", "Home Assistant, Node-RED, openHAB", "automation", r"\b(home ?assistant|node-?red|openhab|homebridge)\b"),
    # Phones and tablets
    ("Apple", "iPad", "tablet", r"ipad"),
    ("Samsung", "Galaxy Tab", "tablet", r"galaxy ?tab"),
    ("Amazon", "Fire tablets and Kindles", "tablet", r"\bfire ?(hd|tablet|max|\d)|kindle"),
    (ANY, "Tablets", "tablet", r"\btablet\b"),
    ("Apple", "iPhone, iPod", "mobile", r"iphone|\bipod\b"),
    ("Samsung", "Galaxy phones", "mobile", r"\bgalaxy\b"),
    ("Google", "Pixel phones", "mobile", r"\bpixel\b"),
    (ANY, "Android and other mobile phones", "mobile", r"\b(android|mobile|smart ?phone|oneplus|redmi|ios)\b|'s phone\b"),
    # CCTV
    ("Annke", "DVRs and NVRs", "recorder", r"annke(?!.*cam)"),
    ("Hikvision, Reolink, Dahua, EZVIZ", "NVRs and DVRs", "recorder", r"\b(nvr|dvr|recorder)\b"),
    # Smart plugs and switches: before network switches, or "Smart Switch" would be taken for one
    ("Meross", "Smart plugs", "plug", r"meross.*\bplug|\bmss[1-4]\d\d|\bmss6\d\d"),
    ("Meross", "Smart light switches", "smartswitch", r"meross.*\b(switch|dimmer)|\bmss5\d\d"),
    ("Meross", "Energy monitors", "energy", r"meross.*\benergy|\bmeross em"),
    ("Meross", "Garage doors, bulbs, thermostats and the rest", "smart", r"meross|\bmsg\d{3}\b"),
    ("Amazon", "Amazon smart plugs", "plug", r"amazon ?plug"),
    ("TP-Link", "Kasa and Tapo plugs", "plug", r"\b(hs1\d\d|kp1\d\d|ep\d\d|tapo ?p\d+)\b"),
    ("TP-Link", "Kasa and Tapo bulbs", "light", r"\b(kl\d{3}|lb\d{3}|tapo ?l\d+)\b"),
    ("Lightwave", "Smart plugs and sockets", "plug", r"lightwave.*(plug|socket)"),
    ("Lightwave", "Dimmers and light switches", "smartswitch", r"lightwave.*(dimmer|switch|light\b)"),
    ("Lightwave", "Link and Link Plus hubs", "hub", r"lightwave"),
    ("Shelly", "Energy meters", "energy", r"shelly.*(\bem\b|\bpm\b|3em)"),
    ("Shelly", "Relays and plugs", "smartswitch", r"shelly"),
    (ANY, "Smart plugs and sockets", "plug", r"smart ?(plug|socket)|\b(plug|socket)\b"),
    (ANY, "Smart light switches and dimmers", "smartswitch", r"(smart|light|wall) ?switch|\bdimmer\b"),
    # Doorbells
    ("Ring", "Doorbells, chimes and cameras", "doorbell", r"\bring\b|ring ?(chime|doorbell)"),
    ("Google Nest", "Nest Doorbell", "doorbell", r"nest.*doorbell|nest ?hello"),
    ("Eufy", "Doorbells", "doorbell", r"eufy.*doorbell"),
    (ANY, "Doorbells", "doorbell", r"door ?bell"),
    # Alarms
    ("Texecom", "Burglar alarm panels", "alarm", r"texecom"),
    ("Google Nest", "Nest Protect smoke alarms", "alarm", r"nest ?protect"),
    ("X-Sense", "Smoke alarm base stations", "alarm", r"\bsbs50\b|x-?sense"),
    ("Yale", "Smart alarms", "alarm", r"\byale\b"),
    ("Ajax", "Alarm hubs", "alarm", r"\bajax\b"),
    (ANY, "Burglar, smoke and CO alarms", "alarm", r"\b(alarm|burglar|intruder|smoke detector)\b"),
    # Heating
    ("Hive", "Heating", "heating", r"hive.*(heating|thermostat|trv)"),
    ("Google Nest", "Nest thermostats", "heating", r"nest.*thermostat"),
    ("Tado", "Smart thermostats", "heating", r"\btado"),
    ("ecobee", "Smart thermostats", "heating", r"ecobee"),
    ("Honeywell", "evohome", "heating", r"evohome|honeywell"),
    (ANY, "Thermostats, boilers and heat pumps", "heating", r"thermostat|\btrvs?\b|\bboiler\b|\bheating\b|heat ?pump"),
    # Energy
    ("Enphase", "Envoy solar gateways", "energy", r"\benvoy\b|enphase"),
    ("SolarEdge", "Inverters", "energy", r"solar ?edge"),
    ("GivEnergy", "Inverters and batteries", "energy", r"giv ?energy"),
    ("myenergi", "zappi, eddi and hub", "energy", r"myenergi|\bzappi\b|\beddi\b"),
    ("Tesla", "Powerwall and Wall Connector", "energy", r"powerwall|tesla ?wall"),
    ("Octopus", "Home Mini", "energy", r"\boctopus.*mini|octo ?cad"),
    (ANY, "Solar, home batteries, car chargers and smart meters", "energy", r"\bsolar\b|\binverter\b|\bev ?charger\b|car charger|smart ?meter|energy ?(monitor|meter)"),
    # Speakers and audio
    ("Sonos", "Speakers and soundbars", "speaker", r"sonos"),
    ("Amazon", "Echo and Alexa", "speaker", r"\becho\b|alexa|\bamazon [0-9a-f]{8,}"),
    ("Google Nest", "Nest and Home speakers", "speaker", r"google ?home|nest ?(mini|hub|audio)"),
    ("Apple", "HomePod", "speaker", r"homepod"),
    ("Bose", "Speakers and soundbars", "speaker", r"\bbose\b"),
    ("Denon", "AV receivers and HEOS", "speaker", r"\bdenon\b|\bheos\b"),
    (ANY, "Speakers, soundbars and AV receivers", "speaker", r"\b(speakers?|soundbar|marantz|avr|chromecast audio)\b"),
    # TVs and screens
    ("LG", "webOS TVs", "tv", r"webos ?tv|\blg ?webos"),
    ("Samsung", "TVs", "tv", r"samsung.*\btv\b|\btizen\b"),
    ("Google", "Chromecast and Google TV", "tv", r"chromecast|google ?tv"),
    ("Roku", "Players and TVs", "tv", r"\broku\b"),
    ("Apple", "Apple TV", "tv", r"apple ?tv"),
    ("Amazon", "Fire TV", "tv", r"\bfire ?(tv|stick)\b"),
    ("Sky", "Sky Q, Glass and Stream", "tv", r"\bsky ?(q|box|glass|stream|mini)\b"),
    ("Netgear", "NeoTV players", "tv", r"\bntv\d{3}\b|neotv"),
    ("Nixplay", "Photo frames", "tv", r"nixplay"),
    (ANY, "TVs, set-top boxes, projectors and photo frames", "tv", r"\btv\b|bravia|projector|set-?top|photo ?frame"),
    # Hubs
    ("Logitech", "Harmony hubs", "hub", r"harmony ?hub"),
    ("Hive", "Hubs", "hub", r"\b(my)?hive"),
    ("Philips Hue", "Hue Bridge", "hub", r"\bhue\b"),
    ("IKEA", "Trådfri and Dirigera", "hub", r"tr[aå]dfri|dirigera"),
    ("SmartThings", "Hubs", "hub", r"smart ?things"),
    ("Aqara", "Hubs and sensors", "hub", r"aqara"),
    ("SwitchBot", "Hubs", "hub", r"switch ?bot"),
    (ANY, "Zigbee, Z-Wave and Matter hubs", "hub", r"zigbee|z-?wave|smart ?hub"),
    # Appliances
    ("Roborock", "Robot vacuums", "appliance", r"roborock"),
    ("iRobot", "Roomba", "appliance", r"roomba|irobot"),
    ("Dyson", "Fans and purifiers", "appliance", r"\bdyson\b"),
    ("Miele", "Appliances", "appliance", r"\bmiele\b"),
    (ANY, "Vacuums, washing machines, ovens and fridges", "appliance", r"vacuum|washing ?machine|\bwasher\b|\bdryer\b|dishwasher|\bfridge\b|\bfreezer\b|\boven\b|\bkettle\b|air ?fryer"),
    # Lights: late, because the word turns up in other names
    ("WiZ", "Bulbs", "light", r"\bwiz\b"),
    ("LIFX", "Bulbs", "light", r"\blifx\b"),
    ("Nanoleaf", "Panels and bulbs", "light", r"nanoleaf"),
    ("Govee", "Lights", "light", r"\bgovee\b"),
    ("Yeelight", "Bulbs", "light", r"yeelight"),
    (ANY, "Smart bulbs, lamps and light strips", "light", r"\b(lights?|lamps?|bulbs?|led ?strip)\b"),
    # Anything else smart
    (ANY, "Games consoles", "smart", r"x-?box|play ?station|\bps[45]\b|nintendo|games? ?console"),
    ("Tuya", "Smart Life and other brands made by Tuya", "smart", r"\btuya\b|\blwip\d?\b"),
    ("Espressif", "ESP32 and ESP8266 boards", "smart", r"\bespressif\b|\besp ?[0-9a-f]{6}\b|\bespdevice\b"),
    (ANY, "Tasmota, ESPHome and other smart devices", "smart", r"tasmota|esphome|\biot\b|simplelink"),
    # The network and everything that serves it
    ("Netgear", "Switches", "switch", r"\bnetgear.*switch|\bgs\d{3}[a-z]"),
    ("TP-Link, Netgear, Cisco, Zyxel", "Switches", "switch", r"\b(switch|sg\d+|gs\d+|catalyst)\b"),
    (ANY, "Internet, broadband and WAN checks", "connection", r"\b(internet|broadband|wan|isp|fibre|fiber|starlink|4g|5g)\b"),
    (ANY, "Access points and mesh", "wifi", r"\b(ap|wifi|wi-fi|mesh|eap\d*|orbi|deco)\b"),
    (ANY, "Routers", "router", r"\b(router|hub|bt hub|virgin|sky ?hub|fritz\w*)\b"),
    (ANY, "Firewalls", "firewall", r"\b(firewall|pfsense|opnsense|fortigate|sophos|watchguard)\b"),
    ("QNAP, Synology, Asustor, TrueNAS", "Any NAS", "storage", r"\b(\w*nas\d*|qnap|synology|asustor|truenas|unraid|diskstation)\b"),
    ("Hikvision, Reolink, Dahua, EZVIZ", "Cameras", "camera", r"\b(\w*cams?|cameras?|ipc)\b"),
    ("APC, Eaton, CyberPower, Victron", "UPS and battery backup", "ups", r"\b(ups|apc|eaton|cyberpower|victron|cerbo)\b"),
    ("Yealink, Poly, Grandstream", "Desk phones", "phone", r"\b(phone|yealink|poly|grandstream|voip|sip)\b"),
    ("HP, Brother, Canon, Epson, Kyocera, Xerox, Lexmark", "Printers", "printer", r"\bprinter|\b(brother|epson|canon|kyocera|xerox|lexmark|laserjet|officejet|deskjet|hp)\b|^br[wn][0-9a-f]{6}|\bnpi[0-9a-f]{6}"),
    (ANY, "DNS, VPN and other services", "app", r"\b(dns|pi-?hole|adguard|vpn|plex|jellyfin|docker|mail)\b"),
    (ANY, "Backups", "backup", r"\b(backup|veeam|borg|restic)\b"),
    (ANY, "Servers and virtual machine hosts", "server", r"\b(\w*server|srv\d*|dc\d+|esxi|proxmox|hyper-v|raspberry|pi ?\d*)\b"),
]


def _entry(maker: str, examples: str, type_key: str, pattern: str, how: str = "Name", sure: bool = False) -> dict:
    """One line of the catalogue, with its pattern ready to use."""
    return {"maker": maker, "examples": examples, "type": type_key, "how": how, "sure": sure, "looks_like": re.compile(pattern, re.IGNORECASE)}


THREE_D = {"maker": ", ".join(MAKES), "examples": "All their 3D printers", "type": "printer3d", "how": "Name", "sure": False, "looks_like": None}
CATALOGUE = [*(_entry(*line, how="UniFi model", sure=True) for line in UNIFI), THREE_D, *(_entry(*line) for line in BY_NAME)]


@lru_cache(maxsize=4096)  # the same few names are asked about every time a page is drawn
def look_up(text: str, unifi: bool = False) -> dict | None:
    """The first line of the catalogue that fits a name, or None. UniFi's own models only count for things UniFi told us about."""
    spaced = re.sub(r"[_.\-]+", " ", text)
    for entry in CATALOGUE:
        if entry["how"] == "UniFi model" and not unifi:
            continue
        if is_one(text) if entry is THREE_D else entry["looks_like"].search(text) or entry["looks_like"].search(spaced):
            return entry
    return None


def maker_in(name: str) -> str:
    """Who made something, if its name says so: "Meross" for "Meross Smart Plug 0a:11". "" when it doesn't."""
    entry = look_up(name)
    if entry is THREE_D:
        return next((make for make in MAKES if which(name).startswith(make)), "")
    if not entry or entry["maker"] == ANY:
        return ""
    several = entry["maker"].split(", ")  # a line for several makers only counts if the name has one of them in it
    return several[0] if len(several) == 1 else next((maker for maker in several if re.search(rf"\b{re.escape(maker)}\b", name, re.IGNORECASE)), "")
