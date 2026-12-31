"""
Settings you can change from the dashboard, kept between restarts.

What it does:
    Holds the choices made on the Settings window: whether updates install
    themselves, and what to watch: the UniFi network, Home Assistant, and QNAP
    storage (one login, any number of addresses), device types, the wall
    screen (on or off, and the secret part of its address), sign-in on site
    (the local HTTPS address and Microsoft Entra), how much history to keep,
    alerts by email, phone and chat, maintenance windows, websites whose certificates are checked,
    the network scan, things watched by a simple check, switches and what's
    plugged into what, updates to leave out, the Azure and AWS
    accounts whose storage and costs are read, what the makers of smart things
    need, and the plan of the building. Anything set up
    here takes the place of the same kind of entry in config.yaml. Also what
    the updater last reported, and the "check now" / "update now" requests
    waiting for it. Everything is saved to settings.json in the data folder,
    so it survives restarts and updates.

    Passwords, keys and tokens are kept in that file (readable only by Box
    Beacon) and are never sent back to the browser: the Settings window only
    learns whether one has been saved.

What uses it:
    app/main.py - the Settings window's API and the updater's API.

What it needs:
    app/files.py, and a data folder it can write to (BOXBEACON_DATA_DIR, /data in Docker).
"""

from __future__ import annotations

import json
import math
import os
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

from .files import read_json, write_private
from .mailer import EMAIL, GETS, HOST, MAX_RECIPIENTS
from .local_tls import check_addresses, https_link
from .this_computer import how_to
from .wall import check_frame_hosts

# If the updater has not been in touch for this long, the Settings window
# says it is not running. It normally checks in every 5 minutes.
UPDATER_SILENT_AFTER_SECONDS = 20 * 60

DEFAULTS = {
    "auto_update": True,  # install new versions automatically
    "check_requested": False,  # someone pressed "Check now"
    "update_requested": False,  # someone pressed "Update now"
    "updater": {},  # the updater's last report
    "qnap": {"username": "", "password": "", "devices": []},  # QNAPs added in Settings
    "unifi": {"url": "", "api_key": "", "username": "", "password": "", "site": "default"},
    "homeassistant": {
        "url": "", "token": "",
        # What counts as a problem: [amber at, red at]
        "unavailable": [5, 20],  # entities Home Assistant can't reach
        "errors": [1, 10],  # errors in its log in the last hour
        "warn_on_updates": True,  # pending updates show as a warning
        "ignore": ["sensor.*_firmware"],  # entity patterns to leave out of the count
    },
    "agent_updates": True,  # Settings → Agents: agents that can update themselves do (app/agent_updates.py)
    # Settings → Device types: a type chosen for a device (device id -> type), your own rules, short names, and which
    # model a 3D printer is, where a person has chosen it from the list. "looked_again" is rename_old_types()'s note to itself.
    "device_types": {"assign": {}, "rules": [], "short": {}, "model": {}, "looked_again": False},
    # Settings → Wall screen: off until switched on; the secret part of its address (see app/wall.py). "name" is what screens
    # call it, if a person typed one, and "seen_as" the name that was noticed. "https" has a "seen_as" for the dashboard.
    # "building" is whether it takes turns with the plan of the building.
    "wall": {"enabled": False, "secret": "", "frame_from": [], "name": "", "seen_as": "", "building": False},
    # Settings → Sign-in on site: the local HTTPS address (app/local_tls.py) and Microsoft Entra (app/entra.py).
    # "own" is true once somebody's own certificate has been used (app/own_certificate.py): from then on it's the only one.
    "https": {"enabled": False, "addresses": [], "own": False, "seen_as": ""},
    "entra": {"enabled": False, "tenant": "", "client_id": "", "secret": "", "allowed": []},
    # Settings → History (app/history.py): days of every reading, the most space, then one average a day.
    "history": {"days": 30, "max_gb": 30, "daily": True, "daily_days": 365, "event_days": 365},
    # Settings → Alerts: phones, Teams, Slack and webhooks (app/messages.py). "link" is the address messages point to, "new_devices" says when
    # something joins (app/arrivals.py), and after "nobody_after" minutes without a response the backup is told.
    "alerts": {"channels": [], "link": "", "new_devices": True, "nobody_after": 30},
    # The email part of Settings → Alerts (app/mailer.py).
    "email": {"enabled": False, "how": "m365", "from": "", "tenant": "", "client_id": "", "secret": "",
              "host": "", "port": 587, "username": "", "password": "", "recipients": []},
    "maintenance": {"windows": []},  # the Maintenance screen (app/maintenance.py)
    "certificates": {"sites": [], "amber": 14, "red": 3},  # the Certificates screen (app/certs.py)
    "scan": {"auto": False, "networks": []},  # the New devices screen (app/scan.py)
    "watch": {"checks": []},  # things added from New devices and watched by a simple check
    # What's plugged into what, where a person has said so: device id -> the device it's connected through, and its port there.
    "behind": {"set": {}, "ports": {}},
    # Switches (app/switch_finder.py): the read-only name made up for them, other names to try, the ones that answer,
    # the ones added by hand, and ports with several devices on them that aren't a hidden switch.
    "switches": {"snmp": "", "also": [], "watch": [], "told": [], "not_switches": [], "named": [], "way_out": {}},
    # The Updates page (app/patches.py): lines skipped until there's something newer, and when a person last looked by hand.
    "patches": {"skipped": {}, "looked": {}},
    "update_plan": {},  # which machines are updated when (app/update_controller.py says what it starts with)
    "keys": {"all": []},  # keys for other programs, as fingerprints (app/keys.py)
    # AI assistants that may look (app/assistants.py). None until someone connects one.
    "assistants": {"all": []},
    "too_old": {},  # what people found out about things whose maker may have stopped fixing them (app/too_old.py)
    # What people have written down: where things are, who to call and what the next person should know (app/written_down.py).
    "written": {"devices": {}, "people": [], "provider_phone": "", "first": "", "wall": False, "passwords": "", "handover": ""},
    "reports": {"weekly_sent": ""},  # which week's report has gone out, e.g. "2026-W52" (app/weekly.py)
    # Battery backups that were found (app/collectors/ups.py), and ones a person has removed, so they aren't found again.
    "ups": {"watch": [], "not": []},
    # The Internet page (app/internet.py). The speeds are what the provider promised, in Mb/s, or None.
    "internet": {"on": True, "tests_a_day": 0, "provider": "", "promised_down": None, "promised_up": None},
    "cloud": {"connections": []},  # Settings → Cloud: Azure and AWS, read by app/cloud.py
    # IoT → Makes (app/smart_things.py): whether to read smart things, names a person has given them, and what each make needs:
    # Meross's key with the names from the account, a key for each Hue Bridge, and the two mixtures made from a TP-Link sign-in.
    "smart": {"on": True, "names": {}, "meross": {}, "hue": {}, "tplink": {}},
    # The plan of the building (app/building.py). Empty until somebody draws it or says where something is.
    "building": {"floors": [], "places": {}},
}
MAX_CHECKS = 500
MAX_SWITCHES = 100
MAX_NAMED = 500            # names people have put on ports themselves
SNMP_NAME = re.compile(r"^[!-~]{1,32}$")  # letters, numbers and signs, without spaces
EASY_TO_READ = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0 and O, or 1, l and I
PORT_SPEEDS = (10, 100, 1000, 2500, 5000, 10000, 25000, 40000, 100000)  # Mb/s
MAX_CLOUDS = 20
AWS_KEY = re.compile(r"^AKIA[A-Z0-9]{12,124}$")  # a long-term access key; ones starting ASIA only last a few hours

MAX_IGNORE_PATTERNS = 200
# An entity pattern: lower-case letters, numbers, _ and . with * or ? as wildcards, e.g. sensor.*_battery
ENTITY_PATTERN = re.compile(r"^[a-z0-9_.*?]{1,255}$")

# The secret fields of each connection: never sent to the browser, and kept if left empty.
SECRETS = {"unifi": ("api_key", "password"), "homeassistant": ("token",)}

MAX_QNAPS = 20
# A NAS address: an IP address or a name, optionally with http:// or https://
# in front and :port after, e.g. 192.168.1.20, nas.local:8080, https://10.0.0.5:5001
ADDRESS = re.compile(r"^(?:(https?)://)?([A-Za-z0-9][A-Za-z0-9.-]{0,252})(?::(\d{1,5}))?/?$")


# Nothing in Settings ever shows a saved key again. Without this, anyone who got to an admin's screen could still read one: by putting in the address of a computer of theirs.
TYPE_IT_AGAIN = "The address has changed, so type the {what} again. A saved one is only ever sent to the address it was saved for."


def same_machine(one: str, other: str) -> bool:
    """True when two web addresses are on the same machine, whatever the port."""
    return bool(one) and urlsplit(one).hostname == urlsplit(other).hostname


def check_web_address(text: str, example: str) -> str:
    """Check a web address such as https://192.168.1.5:11443 and return it tidied up.

    Raises ValueError saying what is wrong, with an example of a good one.
    """
    text = str(text or "").strip().rstrip("/")
    try:
        parts = urlsplit(text)
        port_ok = parts.port is None or 1 <= parts.port <= 65535
    except ValueError:  # brackets with no address in them, or a port that is not a number or too big
        raise ValueError(f"'{text}' is not a web address. Use the address you open it with, e.g. {example}.") from None
    if "@" in parts.netloc:
        # Addresses are shown on the page and written in the settings backup, which must never hold a password.
        raise ValueError(f"Leave the username and password out of the address: just {example}.")
    if parts.scheme not in ("http", "https") or not parts.hostname or not port_ok or " " in text or parts.path not in ("",):
        raise ValueError(f"'{text}' is not a web address. Use the address you open it with, e.g. {example}.")
    return text


def check_limits(given, current: list, what: str) -> list:
    """Check an [amber at, red at] pair typed into Settings; keep `current` if none was given."""
    if given is None:
        return current
    try:
        amber, red = (int(str(n).strip()) for n in given)
    except (TypeError, ValueError):
        raise ValueError(f"{what}: amber and red must be whole numbers, e.g. 5 and 20.") from None
    if not 1 <= amber <= 100000 or not 1 <= red <= 100000:
        raise ValueError(f"{what}: use numbers from 1 to 100000.")
    if red < amber:
        raise ValueError(f"{what}: red ({red}) must be the same as or more than amber ({amber}).")
    return [amber, red]


def check_patterns(given, current: list) -> list:
    """Check the ignore list: one entity pattern per line, e.g. sensor.*_battery. Keep `current` if none was given."""
    if given is None:
        return current
    lines = given.splitlines() if isinstance(given, str) else list(given)
    patterns = []
    for line in lines:
        pattern = str(line).strip().lower()
        if not pattern or pattern in patterns:
            continue
        if not ENTITY_PATTERN.match(pattern):
            raise ValueError(f"'{pattern}' is not an entity pattern. Use letters, numbers, _ . and * like sensor.*_battery.")
        patterns.append(pattern)
    if len(patterns) > MAX_IGNORE_PATTERNS:
        raise ValueError(f"Ignore up to {MAX_IGNORE_PATTERNS} patterns.")
    return patterns


def parse_address(text: str) -> dict:
    """Turn what someone typed into host, port and whether to use https.

    Plain addresses use https on port 443, QNAP's default. Port 8080 is QNAP's
    plain-http port, so it uses http unless https:// was typed.
    Raises ValueError with a message for the Settings window if it makes no sense.
    """
    match = ADDRESS.match(text.strip())
    if not match:
        raise ValueError(f"'{text.strip()}' is not an address. Use something like 192.168.1.20 or 192.168.1.20:8080.")
    scheme, host, port = match.groups()
    port = int(port) if port else (8080 if scheme == "http" else 443)
    if not 1 <= port <= 65535:
        raise ValueError(f"Port {port} is not possible: use a number from 1 to 65535.")
    ssl = scheme == "https" or (scheme is None and port != 8080)
    return {"host": host, "port": port, "ssl": ssl}


def version_tuple(text: str) -> tuple[int, ...]:
    """Turn "v0.2.10" or "0.2.10" into (0, 2, 10) so versions compare correctly.

    Compared as text, "0.10.0" would come before "0.9.0"; as numbers it does not.
    Anything that is not a number counts as 0.
    """
    parts = str(text).strip().lstrip("vV").split(".")
    return tuple(int(p) if p.isdecimal() else 0 for p in parts)


class Settings:
    """The dashboard's settings, read from and written to settings.json."""

    def __init__(self, data_dir: str | Path):
        """Load settings.json from the data folder, or start with the defaults."""
        self.path = Path(data_dir) / "settings.json"
        self.certificate_covers = lambda address: True  # Box Beacon's own is made for every address typed. app/main.py changes this for one that isn't
        self.values = json.loads(json.dumps(DEFAULTS))  # a fresh copy, never the shared defaults
        saved, _ = read_json(self.path)  # nothing on the first run, or if the file is damaged: the defaults are safe
        for key, value in saved.items():
            if key not in DEFAULTS or not isinstance(value, type(DEFAULTS[key])):
                continue
            # For grouped settings, fill in anything added since the file was saved.
            self.values[key] = {**self.values[key], **value} if isinstance(value, dict) else value
        # Up to 2.3 only emails had a link, so it was kept with them.
        if (link := self.values["email"].pop("link", "")) and not self.values["alerts"]["link"]:
            self.values["alerts"]["link"] = link
        self.rename_old_types()

    def rename_old_types(self) -> None:
        """Bring settings saved by older versions up to date: the "smarthome" type is now "automation"."""
        types = self.values["device_types"]
        types["assign"] = {dev: ("automation" if t == "smarthome" else t) for dev, t in types["assign"].items()}
        for rule in types["rules"]:
            if rule.get("type") == "smarthome":
                rule["type"] = "automation"
        if not types["looked_again"]:
            # Up to 2.2, something added from New devices that wasn't recognised was put in Other for good. Many are
            # recognised now, such as 3D printers, so those are sorted by themselves again. Done once: anything put in Other since was meant.
            types["assign"] = {dev: t for dev, t in types["assign"].items() if not (t == "other" and dev.startswith("watched:added:"))}
            types["looked_again"] = True
            # CCTV, phones and tablets were part of Hardware then, and smart devices were in Other. Downtime that was planned for those still covers them.
            now_apart = {"hardware": ("cctv", "phones"), "other": ("iot",)}
            for window in self.values["maintenance"]["windows"]:
                areas = {t["id"] for t in window["targets"] if t["kind"] == "area"}
                window["targets"] += [{"kind": "area", "id": new} for old in sorted(areas) for new in now_apart.get(old, ()) if new not in areas]

    def save(self) -> None:
        """Write the settings to disk. They hold passwords, so only Box Beacon may read the file."""
        write_private(self.path, json.dumps(self.values, indent=2))

    # ------------------------------------------------------------ the Settings window
    def set_auto_update(self, on: bool) -> None:
        """Turn automatic updates on or off."""
        self.values["auto_update"] = bool(on)
        self.save()

    def request(self, what: str) -> None:
        """Ask the updater to "check" for a new version, or to "update" now."""
        self.values[f"{what}_requested"] = True
        self.save()

    def public(self, current_version: str, now: float | None = None) -> dict:
        """Everything the Settings window shows."""
        now = time.time() if now is None else now
        report = dict(self.values["updater"])
        last_seen = report.get("seen_at") or 0
        latest = report.get("latest") or ""
        return {
            "version": current_version,
            "auto_update": self.values["auto_update"],
            "check_requested": self.values["check_requested"],
            "update_requested": self.values["update_requested"],
            "computer": how_to(),  # which system it runs on, for the pages that say what to do there
            "updater_running": bool(last_seen) and now - last_seen < UPDATER_SILENT_AFTER_SECONDS,
            "update_available": bool(latest) and version_tuple(latest) > version_tuple(current_version),
            "updater": report,
            "qnap": {
                "username": self.values["qnap"]["username"],
                "password_saved": bool(self.values["qnap"]["password"]),  # never the password itself
                "devices": self.values["qnap"]["devices"],
            },
            "unifi": self.safe_view("unifi"),
            "homeassistant": self.safe_view("homeassistant"),
        }

    def safe_view(self, kind: str) -> dict:
        """A connection's settings for the browser: secrets replaced by whether one is saved."""
        values = dict(self.values[kind])
        for secret in SECRETS[kind]:
            values[f"{secret}_saved"] = bool(values.pop(secret))
        values["configured"] = bool(values["url"])
        return values

    # ------------------------------------------------------------ UniFi and Home Assistant
    def set_unifi(self, url: str, api_key: str = "", username: str = "", password: str = "", site: str = "") -> None:
        """Check and save the UniFi connection. Empty key or password boxes keep what was saved for this address.

        Sign-in is either an API key, or a username and password: whichever is
        filled in now wins, and the other kind is cleared so it cannot linger.
        """
        url = check_web_address(url, "https://192.168.1.5:11443")
        old = self.values["unifi"]
        if not (api_key or password) and (old["api_key"] or old["password"]) and not same_machine(old["url"], url):
            raise ValueError(TYPE_IT_AGAIN.format(what="key or password"))
        username = str(username or "").strip()
        if api_key:
            sign_in = {"api_key": str(api_key).strip(), "username": "", "password": ""}
        elif username:
            new_password = str(password or "") or (old["password"] if username == old["username"] else "")
            if not new_password:
                raise ValueError("Enter the UniFi password for that username.")
            sign_in = {"api_key": "", "username": username, "password": new_password}
        elif old["api_key"]:
            sign_in = {"api_key": old["api_key"], "username": "", "password": ""}
        else:
            raise ValueError("Enter a UniFi API key, or a username and password.")
        site = str(site or "").strip() or "default"
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", site):
            raise ValueError("The site name is usually 'default'. Use letters, numbers, - or _ only.")
        self.values["unifi"] = {"url": url, **sign_in, "site": site}
        self.save()

    def set_homeassistant(self, url: str, token: str = "", unavailable=None, errors=None,
                          warn_on_updates=None, ignore=None) -> None:
        """Check and save the Home Assistant connection and what counts as a problem.

        An empty token box keeps the one saved for this address. Limits, the updates choice and
        the ignore list keep their current values when not given.
        """
        old = self.values["homeassistant"]
        url = check_web_address(url, "http://192.168.1.101:8123")
        token = str(token or "").strip()
        if not token and old["token"] and not same_machine(old["url"], url):
            raise ValueError(TYPE_IT_AGAIN.format(what="token"))
        token = token or old["token"]
        if not token:
            raise ValueError("Enter a Home Assistant long-lived access token.")
        if not re.fullmatch(r"[A-Za-z0-9._-]{20,1000}", token):
            raise ValueError("That doesn't look like a Home Assistant token. Copy the whole token, with no spaces.")
        self.values["homeassistant"] = {
            "url": url,
            "token": token,
            "unavailable": check_limits(unavailable, old["unavailable"], "Unavailable entities"),
            "errors": check_limits(errors, old["errors"], "Errors in the log"),
            "warn_on_updates": old["warn_on_updates"] if warn_on_updates is None else bool(warn_on_updates),
            "ignore": check_patterns(ignore, old["ignore"]),
        }
        self.save()

    def forget(self, kind: str) -> None:
        """Stop watching a connection set up in Settings (config.yaml is used again, if it has one)."""
        self.values[kind] = json.loads(json.dumps(DEFAULTS[kind]))
        self.save()

    def adopt(self, kind: str, entry: dict) -> None:
        """Copy a connection from config.yaml into Settings, secrets and all, without them visiting the browser."""
        if kind == "unifi":
            self.set_unifi(entry.get("url", ""), entry.get("api_key", ""), entry.get("username", ""),
                           entry.get("password", ""), entry.get("site", "default"))
        else:
            self.set_homeassistant(entry.get("url", ""), entry.get("token", ""), entry.get("unavailable"),
                                   entry.get("errors"), entry.get("warn_on_updates"), entry.get("ignore_entities"))

    # ------------------------------------------------------------ device types
    def set_device_type(self, device_id: str, type_key: str | None, types: dict) -> None:
        """Put one device in a type of your choice, or give it back to automatic sorting (None)."""
        assign = self.values["device_types"]["assign"]
        if type_key in (None, "", "auto"):
            assign.pop(device_id, None)
        elif type_key in types:
            if len(assign) >= 2000 and device_id not in assign:
                raise ValueError("That's a lot of chosen types. Use a rule instead, e.g. 'Name contains cam'.")
            assign[str(device_id)[:200]] = type_key
        else:
            raise ValueError("Choose one of the types in the list.")
        self.save()

    def set_short_name(self, device_id: str, text: str | None) -> None:
        """Give one device your own short name for its bubble, or "" for the automatic one."""
        from .device_types import check_short

        short = self.values["device_types"].setdefault("short", {})
        if text in (None, "", "auto"):
            short.pop(device_id, None)
        else:
            if len(short) >= 2000 and device_id not in short:
                raise ValueError("That's a lot of short names. Rename some devices instead.")
            short[str(device_id)[:200]] = check_short(text)
        self.save()

    def set_model(self, device_id: str, model: str | None, known: set[str]) -> None:
        """Say which model a 3D printer is, from the list, or "" to go by its name."""
        chosen = self.values["device_types"]["model"]
        if model in (None, "", "auto"):
            chosen.pop(device_id, None)
        elif model in known:
            chosen[str(device_id)[:200]] = model
        else:
            raise ValueError("Choose one of the models in the list.")
        self.save()

    def add_type_rule(self, field: str, value: str, type_key: str, fields: dict, types: dict, limit: int) -> None:
        """Add one of your own rules, e.g. name contains "cam" goes in Cameras."""
        value = str(value or "").strip()
        rules = self.values["device_types"]["rules"]
        if field not in fields:
            raise ValueError("Choose what the rule looks at: the name or the address.")
        if not 1 <= len(value) <= 60:
            raise ValueError("Type 1 to 60 characters for the rule to look for, e.g. cam or 192.168.2.")
        if type_key not in types:
            raise ValueError("Choose the type these devices go in.")
        if len(rules) >= limit:
            raise ValueError(f"You can have up to {limit} rules. Remove one you no longer need first.")
        if any(r["field"] == field and r["value"].casefold() == value.casefold() for r in rules):
            raise ValueError("There is already a rule like that. Change its type by removing it and adding it again.")
        rules.append({"field": field, "value": value, "type": type_key})
        self.save()

    def remove_type_rule(self, index: int) -> None:
        rules = self.values["device_types"]["rules"]
        if not 0 <= index < len(rules):
            raise ValueError("That rule isn't there any more. Close Settings and open it again.")
        del rules[index]
        self.save()

    def set_wall(self, on: bool) -> None:
        """Switch the wall screen on or off. The first time it's switched on, it gets its secret address.

        Switching it off and on again keeps the same address, so screens don't
        need setting up again; use new_wall_address() to cut them off.
        """
        wall = self.values["wall"]
        wall["enabled"] = bool(on)
        if wall["enabled"] and not wall["secret"]:
            wall["secret"] = secrets.token_urlsafe(24)
        self.save()

    def new_wall_address(self) -> None:
        """Replace the wall screen's secret address: every screen using the old one stops working."""
        self.values["wall"]["secret"] = secrets.token_urlsafe(24)
        self.save()

    def set_wall_frames(self, hosts: list) -> list[str]:
        """Save the pages allowed to show the wall screen inside themselves (e.g. Home Assistant).

        Each entry is tidied by check_frame_hosts(); a bad one raises ValueError and nothing is saved.
        """
        if not isinstance(hosts, list):
            raise ValueError("Send a list of addresses.")
        tidy = check_frame_hosts(hosts)
        self.values["wall"]["frame_from"] = tidy
        self.save()
        return tidy

    def set_wall_building(self, on: bool) -> None:
        """Let the wall screen take turns with the plan of the building, or not."""
        self.values["wall"]["building"] = bool(on)
        self.save()

    def set_wall_name(self, name) -> None:
        """Save the name screens use for the wall screen, or "" to go by the one they're seen using."""
        name = str(name or "").strip()
        if name:
            name = check_addresses(name)[0]
            if not self.certificate_covers(name):
                raise ValueError(f"Your certificate isn't for {name}, so screens would show a warning. Use a name it covers.")
        self.values["wall"]["name"] = name
        self.save()

    def notice_name(self, of: str, name: str) -> None:
        """Keep the name that screens ("wall") or people ("https") were seen using."""
        self.values[of]["seen_as"] = name
        self.save()

    def wall_name(self) -> str:
        """The wall screen's own name: the one a person typed, or the one screens use. "" when there's neither."""
        wall = self.values["wall"]
        return next((name for name in (wall["name"], wall["seen_as"]) if name and self.certificate_covers(name)), "")

    def wall_secret(self) -> str:
        """The secret part of the wall screen's address, or "" while the wall screen is off."""
        wall = self.values["wall"]
        return wall["secret"] if wall["enabled"] else ""

    # ------------------------------------------------------------ sign-in on site
    def set_https(self, on: bool, addresses) -> None:
        """Switch the local HTTPS address on or off, for the addresses people type to reach Box Beacon."""
        https = self.values["https"]
        if on or addresses:
            https["addresses"] = check_addresses(addresses if addresses is not None else https["addresses"])
        https["enabled"] = bool(on)
        self.save()

    def https_address(self) -> str:
        """The first name or address for the dashboard that the certificate is good for, or "" when there isn't one.

        The wall screen's name leads to the same machine, but nobody should be sent to the dashboard by it.
        """
        https = self.values["https"]
        good = [a for a in [*https["addresses"], https["seen_as"]] if a and self.certificate_covers(a)]
        return next((a for a in good if a != self.wall_name()), good[0] if good else "")

    def set_own_certificate(self, used: bool) -> None:
        """Remember that somebody's own certificate is the one to use, or that they've gone back to Box Beacon's."""
        if self.values["https"]["own"] != used:
            self.values["https"]["own"] = used
            if not used:  # the names that were noticed belonged to that certificate
                self.values["https"]["seen_as"] = self.values["wall"]["seen_as"] = ""
            self.save()

    def set_entra(self, on: bool, tenant: str, client_id: str, secret: str = "", allowed=None) -> None:
        """Check and save Microsoft Entra sign-in. An empty secret box keeps the saved secret."""
        from .entra import TENANT_ID, check_allowed

        tenant, client_id = str(tenant or "").strip().lower(), str(client_id or "").strip().lower()
        if not TENANT_ID.match(tenant):
            raise ValueError("The tenant ID looks like 1a2b3c4d-1234-... (36 characters). Copy the "
                             "Directory (tenant) ID from the app registration's Overview page.")
        if not TENANT_ID.match(client_id):
            raise ValueError("The client ID looks like 1a2b3c4d-1234-... (36 characters). Copy the "
                             "Application (client) ID from the app registration's Overview page.")
        old = self.values["entra"]
        secret = str(secret or "").strip() or (old["secret"] if old["client_id"] == client_id else "")
        if not secret:
            raise ValueError("Paste the client secret's Value (not its Secret ID) from Certificates & secrets.")
        if on and not self.values["https"]["enabled"]:
            raise ValueError("Switch on the local HTTPS address first: Microsoft only signs people in to https addresses.")
        self.values["entra"] = {"enabled": bool(on), "tenant": tenant, "client_id": client_id, "secret": secret,
                                "allowed": check_allowed(allowed if allowed is not None else old["allowed"])}
        self.save()

    def forget_entra(self) -> None:
        """Clear the Entra settings, secret included."""
        self.values["entra"] = json.loads(json.dumps(DEFAULTS["entra"]))
        self.save()

    def entra_ready(self) -> bool:
        """True when Entra sign-in is switched on, fully set up, and the HTTPS address is on."""
        entra = self.values["entra"]
        return bool(entra["enabled"] and entra["tenant"] and entra["client_id"] and entra["secret"]
                    and self.values["https"]["enabled"])

    # ------------------------------------------------------------ history
    def set_history(self, given: dict) -> None:
        """Check and save how much history to keep."""
        def number(name: str, words: str, least: int, most: int, unit: str) -> int:
            """One of the boxes, as a whole number within its limits."""
            try:
                value = int(str(given.get(name)).strip())
            except ValueError:
                value = -1
            if not least <= value <= most:
                raise ValueError(f"{words}: use a whole number from {least} to {most} {unit}.")
            return value

        self.values["history"] = {
            "days": number("days", "Keep every reading for", 1, 90, "days"),
            "max_gb": number("max_gb", "Use no more than", 1, 1000, "GB"),
            "daily": bool(given.get("daily")),
            "daily_days": number("daily_days", "Keep daily averages for", 30, 1825, "days"),
            "event_days": number("event_days", "Keep errors and events for", 30, 1825, "days"),
        }
        self.save()

    # ------------------------------------------------------------ email alerts
    def set_email(self, given: dict) -> None:
        """Check and save how alerts are emailed. Empty secret and password boxes keep what was saved."""
        old = self.values["email"]
        text = lambda name: str(given.get(name) or "").strip()  # noqa: E731
        new = {"enabled": bool(given.get("enabled")), "how": text("how"), "from": text("from").lower(),
               "tenant": text("tenant").lower(), "client_id": text("client_id").lower(), "secret": text("secret"),
               "host": text("host").lower(), "port": 587 if given.get("port") in (None, "") else given["port"], "username": text("username"),
               "password": str(given.get("password") or ""), "recipients": self._check_recipients(given.get("recipients"))}
        if new["how"] not in ("m365", "smtp"):
            raise ValueError("Choose a Microsoft 365 mailbox or an SMTP relay.")
        if not EMAIL.match(new["from"]):
            raise ValueError("Send from needs an email address, e.g. alerts@example.com.")
        try:
            new["port"] = int(new["port"])
        except (TypeError, ValueError):
            new["port"] = 0
        if new["how"] == "m365":
            self._check_mail_app(new, old)
            # Keep what's saved for the other way of sending, so switching back is easy.
            new.update({name: old[name] for name in ("host", "port", "username", "password")})
        else:
            if not HOST.match(new["host"]) or not 1 <= new["port"] <= 65535:
                raise ValueError("Type the mail server's name and port, e.g. mail.example.com and 587.")
            if not new["password"] and new["username"] == old["username"] and new["host"] == old["host"]:
                new["password"] = old["password"]
            if new["username"] and not new["password"]:
                raise ValueError("Type the password for that username.")
            new.update({name: old[name] for name in ("tenant", "client_id", "secret")})
        if new["enabled"] and not new["recipients"]:
            raise ValueError("Add at least one person to email before switching alerts on.")
        self.values["email"] = new
        self.save()

    def _check_mail_app(self, new: dict, old: dict) -> None:
        """Check the Microsoft 365 app's details, using the saved secret when the box is empty."""
        from .entra import TENANT_ID

        if not TENANT_ID.match(new["tenant"]) or not TENANT_ID.match(new["client_id"]):
            raise ValueError("The tenant ID and application ID each look like 1a2b3c4d-1234-... (36 characters). Copy them "
                             "from the app registration's Overview page.")
        if not new["secret"]:
            entra = self.values["entra"]
            # The same app may already be set up for signing in with Microsoft: use the secret saved there.
            new["secret"] = (old["secret"] if old["client_id"] == new["client_id"] else "") or \
                (entra["secret"] if entra["client_id"] == new["client_id"] else "")
        if not new["secret"]:
            raise ValueError("Paste the client secret's Value (not its Secret ID) from Certificates & secrets.")

    @staticmethod
    def _check_recipients(given) -> list[dict]:
        """Check who gets the emails: [{"email": ..., "gets": one of GETS, "weekly": true for the weekly report}]."""
        people = []
        for row in [r for r in given if isinstance(r, dict)] if isinstance(given, list) else []:
            email = str(row.get("email") or "").strip().lower()
            if not email:
                continue
            if not EMAIL.match(email):
                raise ValueError(f"'{email}' isn't an email address. Use one like ops@example.com.")
            if row.get("gets") not in GETS:
                raise ValueError(f"Choose what {email} gets: everything, critical and down, down only, or only if nobody responds.")
            if row["gets"] == "none" and not row.get("weekly"):
                raise ValueError(f"{email} gets no alerts and no weekly report. Choose one of them, or take them off the list.")
            if email in [p["email"] for p in people]:
                raise ValueError(f"{email} is on the list twice. Remove one.")
            people.append({"email": email, "gets": row["gets"], "weekly": bool(row.get("weekly"))})
        if len(people) > MAX_RECIPIENTS:
            raise ValueError(f"Email up to {MAX_RECIPIENTS} people. A shared mailbox or a group address reaches more.")
        return people

    def email_view(self) -> dict:
        """The email settings for the browser: secrets replaced by whether one is saved."""
        values = dict(self.values["email"])
        for name in ("secret", "password"):
            values[f"{name}_saved"] = bool(values.pop(name))
        entra = self.values["entra"]
        values["signin_app"] = {"tenant": entra["tenant"], "client_id": entra["client_id"]} if entra["secret"] else None
        return values

    # ------------------------------------------------------------ alerts on phones and in chat
    def link(self) -> str:
        """The address of this Box Beacon, for messages to point to. Without one saved, its local https address if that's on."""
        on = self.values["https"]["enabled"] and self.https_address()
        return self.values["alerts"]["link"] or (https_link(on, os.environ.get("BOXBEACON_HTTPS_PORT") or 8444) if on else "")

    def set_alerts(self, given: dict) -> None:
        """Save when to tell people, and the address messages point to. Anything left out stays as it is."""
        alerts = self.values["alerts"]
        link, after = str(given.get("link", alerts["link"]) or "").strip(), str(given.get("nobody_after", alerts["nobody_after"])).strip()
        if link:
            link = check_web_address(link, "https://192.168.1.50:8444")
        if not after.isdecimal() or not 5 <= int(after) <= 1440:
            raise ValueError("Wait from 5 to 1440 minutes (a day) before telling the backup.")
        alerts.update(link=link, nobody_after=int(after), new_devices=bool(given.get("new_devices", alerts["new_devices"])))
        self.save()

    def save_channel(self, given: dict, ident: str = "") -> dict:
        """Add a phone, Teams, Slack or a webhook, or change the one with this id."""
        from .messages import MAX_CHANNELS, check_channel

        channels = self.values["alerts"]["channels"]
        old = self.channel(ident) if ident else None
        entry = check_channel(given, old, check_web_address)
        if any(c["name"].casefold() == entry["name"].casefold() and c is not old for c in channels):
            raise ValueError(f"There's already one called {entry['name']}. Choose another name.")
        if old:
            channels[channels.index(old)] = entry
        elif len(channels) >= MAX_CHANNELS:
            raise ValueError(f"You can have up to {MAX_CHANNELS} phones and channels.")
        else:
            channels.append(entry)
        self.save()
        return entry

    def channel(self, ident: str) -> dict:
        """One phone or channel, by its id."""
        found = next((c for c in self.values["alerts"]["channels"] if c["id"] == ident), None)
        if not found:
            raise ValueError("That one isn't there any more. Someone may have removed it.")
        return found

    def remove_channel(self, ident: str) -> None:
        """Stop telling a phone or channel anything."""
        self.values["alerts"]["channels"].remove(self.channel(ident))
        self.save()

    def has_backup(self) -> bool:
        """True if anyone is to be told only when nobody responds."""
        email = self.values["email"]
        return any(c["gets"] == "backup" and c["on"] for c in self.values["alerts"]["channels"]) or (email["enabled"] and any(p["gets"] == "backup" for p in email["recipients"]))

    # ------------------------------------------------------------ maintenance windows
    def save_window(self, given: dict, areas: dict) -> dict:
        """Add a maintenance window, or change the one with the same id."""
        from .maintenance import MAX_WINDOWS, check_window

        window, windows = check_window(given, areas), self.values["maintenance"]["windows"]
        place = next((n for n, old in enumerate(windows) if old["id"] == window["id"]), None)
        if place is not None:
            windows[place] = window
        elif given.get("id"):
            raise ValueError("That window isn't there any more. Someone may have removed it.")
        elif len(windows) >= MAX_WINDOWS:
            raise ValueError(f"You can plan up to {MAX_WINDOWS} windows. Remove one that's finished first.")
        else:
            windows.append(window)
        self.save()
        return window

    def remove_window(self, window_id: str) -> None:
        """Remove a maintenance window."""
        windows = self.values["maintenance"]["windows"]
        if not any(w["id"] == window_id for w in windows):
            raise ValueError("That window isn't there any more.")
        windows[:] = [w for w in windows if w["id"] != window_id]
        self.save()

    # ------------------------------------------------------------ certificates
    def add_site(self, name: str, address: str) -> dict:
        """Add a website whose certificate should be checked."""
        from .certs import new_site

        site = new_site(name, address, self.values["certificates"]["sites"])
        self.values["certificates"]["sites"].append(site)
        self.save()
        return site

    def remove_site(self, site_id: str) -> None:
        """Stop checking a website that was added."""
        sites = self.values["certificates"]["sites"]
        if not any(site["id"] == site_id for site in sites):
            raise ValueError("That website isn't on the list any more.")
        sites[:] = [site for site in sites if site["id"] != site_id]
        self.save()

    def set_certificate_limits(self, amber, red) -> None:
        """Choose how many days before a certificate runs out it turns amber, then red."""
        try:
            amber, red = int(str(amber).strip()), int(str(red).strip())
        except ValueError:
            raise ValueError("Use whole numbers of days, e.g. amber 14 and red 3.") from None
        if not 0 <= red < amber <= 90:
            raise ValueError("Amber comes first, so it needs more days than red, up to 90. For example amber 14 and red 3.")
        self.values["certificates"].update(amber=amber, red=red)
        self.save()

    # ------------------------------------------------------------ the network scan and simple checks
    def set_scan(self, networks, auto: bool) -> None:
        """Save which networks to scan and whether to do it every hour."""
        from .scan import check_networks

        self.values["scan"] = {"auto": bool(auto), "networks": check_networks(networks)}
        self.save()

    def _new_check(self, name: str, how: str, host: str, port=None, url: str = "", mac: str = "") -> dict:
        """Check what was typed about something to watch, and make the entry for it. Nothing is saved yet."""
        name, host, url = str(name or "").strip(), str(host or "").strip(), str(url or "").strip()
        checks = self.values["watch"]["checks"]
        if not 1 <= len(name) <= 60 or re.search(r"[\x00-\x1f<>]", name):
            raise ValueError("Give it a name of 1 to 60 characters, e.g. Upstairs printer.")
        if any(c["name"].casefold() == name.casefold() for c in checks):
            raise ValueError(f"Something called {name} is already being watched. Choose another name.")
        if len(checks) >= MAX_CHECKS:
            raise ValueError(f"You can watch up to {MAX_CHECKS} things this way.")
        check = {"id": "w-" + secrets.token_hex(4), "name": name}
        if how == "web":
            check["url"] = check_web_address(url or (host if "://" in host else f"http://{host}"), "http://192.168.1.30")
        elif not HOST.match(host):  # also keeps anything starting with "-" away from the ping command
            raise ValueError(f"'{host}' isn't an address. Use something like 192.168.1.30.")
        else:
            check["host"] = host
        if how == "port":
            if not str(port or "").strip().isdecimal() or not 1 <= int(port) <= 65535:
                raise ValueError("Type the port to check, from 1 to 65535, e.g. 9100 for a printer.")
            check["port"] = int(port)
        elif how not in ("ping", "web"):
            raise ValueError("Choose how to check it: is it answering, its web page, or a port.")
        return {**check, "mac": mac} if mac else check

    def add_check(self, name: str, how: str, host: str, port=None, url: str = "", mac: str = "") -> dict:
        """Watch something with nothing installed on it: does it answer, is a port open, or does its web page load."""
        check = self._new_check(name, how, host, port, url, mac)
        self.values["watch"]["checks"].append(check)
        self.save()
        return check

    def add_checks(self, items: list[dict], id_of) -> list[dict]:
        """Watch several things at once, each {"name", "host", "mac", "type"}. A name that's taken gets a number.

        `id_of(check id)` is the device id each will have, to keep the type chosen for it.
        """
        checks, added = self.values["watch"]["checks"], []
        for item in items:
            name = re.sub(r"[\x00-\x1f<>]", "", str(item["name"])).strip()[:55] or item["host"]
            taken, number = {c["name"].casefold() for c in checks}, 2
            free = name
            while free.casefold() in taken:
                free, number = f"{name} {number}", number + 1
            added.append(self._new_check(free, "ping", item["host"], mac=item.get("mac", "")))
            checks.append(added[-1])
            if item["type"] != "other":
                self.values["device_types"]["assign"][id_of(added[-1]["id"])] = item["type"]
        self.save()
        return added

    def follow(self, where_now, mac_at) -> list[str]:
        """Keep up with things whose address has changed, and return the names of any that moved.

        Networks hand out addresses, and now and then a device gets a different one. Its hardware
        address never changes, so that's how it's found again. `where_now(hardware address, address)`
        is the address it has now, and `mac_at(address)` is the hardware address at one.
        """
        moved, changed = [], False
        for check in self.values["watch"]["checks"]:
            address = check.get("host") or urlsplit(check["url"]).hostname or ""
            if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", address):
                continue  # a name looks after itself
            if not check.get("mac"):
                if mac := mac_at(address):
                    check["mac"], changed = mac, True
                continue
            now = where_now(check["mac"], address)
            if now != address:
                if "host" in check:
                    check["host"] = now
                else:
                    check["url"] = check["url"].replace(address, now, 1)
                moved.append(check["name"])
        if moved or changed:
            self.save()
        return moved

    def remove_check(self, name: str) -> bool:
        """Stop watching something added this way. True if it was there."""
        checks = self.values["watch"]["checks"]
        kept = [c for c in checks if c["name"] != name]
        gone = len(kept) != len(checks)
        checks[:] = kept
        if gone:
            self.save()
        return gone

    def remove_checks(self, devices: set[str], id_of) -> list[str]:
        """Stop watching several things, given their device ids. Returns the ones that were there."""
        watch, types = self.values["watch"], self.values["device_types"]
        gone = [id_of(check["id"]) for check in watch["checks"] if id_of(check["id"]) in devices]
        watch["checks"][:] = [check for check in watch["checks"] if id_of(check["id"]) not in devices]
        for device_id in gone:
            for chosen in ("assign", "short", "model"):
                types[chosen].pop(device_id, None)
        if gone:
            self.save()
        return gone

    def rename_checks(self, by_maker: dict[str, str], chosen: dict[str, str]) -> list[str]:
        """Call things by the name in their maker's app, both {hardware address: name}. Returns the new names.

        A name somebody typed is kept. One Box Beacon made up ends in the last part of the hardware address, "Meross smart
        plug 1f:61", so those are changed. `chosen` are names given on the plan of the building, which count for anything.
        """
        checks, changed = self.values["watch"]["checks"], []
        for check in checks:
            mac = check.get("mac", "")
            name = chosen.get(mac) or (by_maker.get(mac, "") if mac and check["name"].endswith(mac[-5:]) else "")
            taken = {other["name"].casefold() for other in checks if other is not check}
            if name and name != check["name"] and name.casefold() not in taken:
                check["name"] = name
                changed.append(name)
        if changed:
            self.save()
        return changed

    # ------------------------------------------------------------ smart things
    def set_smart(self, on: bool) -> None:
        """Read smart things, or leave them alone."""
        self.values["smart"]["on"] = bool(on)
        self.save()

    def save_make(self, key: str, needs: dict) -> None:
        """Keep what a make needs to be read. {} forgets it."""
        self.values["smart"][key] = needs
        self.save()

    # ------------------------------------------------------------ what's plugged into what
    def set_behind(self, device_id: str, parent: str, known: set[str], port: str = "") -> None:
        """Say which device this one is connected through, and on which of its ports if you know. "" to let Box Beacon work it out."""
        chosen, ports, port = self.values["behind"]["set"], self.values["behind"]["ports"], self._port(port)
        if parent and (parent == device_id or parent not in known):
            raise ValueError("Choose a device from the list that it's connected through.")
        ports.pop(device_id, None)
        chosen.pop(device_id, None)
        if parent:
            chosen[device_id] = parent
            if port:
                ports[device_id] = port
        self.save()

    def forget_behind(self, device_id: str) -> None:
        """A device has been removed: forget what it was connected through, and anything that was connected through it."""
        chosen = self.values["behind"]["set"]
        kept = {device: parent for device, parent in chosen.items() if device_id not in (device, parent)}
        if kept != chosen:
            self.values["behind"] = {"set": kept, "ports": {d: p for d, p in self.values["behind"]["ports"].items() if d in kept}}
            self.save()

    # ------------------------------------------------------------ switches
    def snmp_name(self) -> str:
        """The read-only name made up for your switches. It's made the first time it's needed."""
        switches = self.values["switches"]
        if not switches["snmp"]:
            switches["snmp"] = "bb-" + "".join(secrets.choice(EASY_TO_READ) for _ in range(13))  # 16 in all: some switches allow no more than 20
            self.save()
        return switches["snmp"]

    def set_snmp_names(self, name: str, also) -> None:
        """Use your own read-only name, and any others your switches already have."""
        also = also.split() if isinstance(also, str) else [str(n).strip() for n in also if n] if isinstance(also, list) else []
        for given in [name := str(name or "").strip(), *also]:
            if not SNMP_NAME.match(given):
                raise ValueError("A read-only name is 1 to 32 letters, numbers and signs, without spaces.")
        if len(also) > 5:
            raise ValueError("That's more than 5 other names. Switches can share one, so use the same name on more of them.")
        self.values["switches"].update(snmp=name, also=[n for n in dict.fromkeys(also) if n != name])
        self.save()

    def add_switch(self, ident: str, host: str, snmp: str) -> bool:
        """Start watching a switch that answers. True if this changed anything."""
        watch = self.values["switches"]["watch"]
        old = next((s for s in watch if s["id"] == ident), None)
        entry = {"id": ident, "host": host, "name": old["name"] if old else "", "snmp": snmp}
        if entry == old or (old is None and len(watch) >= MAX_SWITCHES):
            return False
        watch[:] = [s for s in watch if s["id"] != ident and s["host"] != host] + [entry]
        self.save()
        return True

    def rename_switch(self, ident: str, name: str) -> None:
        """What you call a switch. "" goes back to the name it gives itself."""
        entry = next((s for s in self.values["switches"]["watch"] if s["id"] == ident), None)
        if entry is None:
            raise ValueError("That switch isn't on the list any more.")
        entry["name"] = self._short_text(name, "name", 60, needed=False)
        self.save()

    def remove_switch(self, ident: str) -> bool:
        """Stop watching a switch, whether it answers or was added by hand. True if it was there."""
        switches, before = self.values["switches"], len(self.values["switches"]["watch"]) + len(self.values["switches"]["told"])
        for kind in ("watch", "told"):
            switches[kind] = [s for s in switches[kind] if s["id"] != ident]
        gone = {f"{kind}:{ident}" for kind in ("switch", "told")}
        switches["named"] = [n for n in switches["named"] if n["on"] not in gone]
        for one in gone:
            switches["way_out"].pop(one, None)
        self.save()
        return len(switches["watch"]) + len(switches["told"]) < before

    @staticmethod
    def _short_text(text, what: str, most: int, needed: bool = True) -> str:
        """A name typed by a person: tidied, and not too long."""
        text = " ".join(str(text or "").split())
        if len(text) > most or re.search(r"[\x00-\x1f<>]", text) or (needed and not text):
            raise ValueError(f"The {what} can be up to {most} characters." if text else f"Give it a {what}.")
        return text

    def save_told_switch(self, given: dict, ident: str = "") -> dict:
        """Add a switch that can't be asked, or change what was said about one."""
        told = self.values["switches"]["told"]
        old = next((s for s in told if s["id"] == ident), None)
        if ident and old is None:
            raise ValueError("That switch isn't on the list any more.")

        def count(name: str, words: str, least: int, most: int) -> int:
            """A whole number of ports."""
            text = str(given.get(name, "") if given.get(name) is not None else "").strip() or "0"
            if not text.isdecimal() or not least <= int(text) <= most:
                raise ValueError(f"{words} is a whole number from {least} to {most}.")
            return int(text)

        def speed(name: str) -> int:
            """One of the speeds a port can have, in Mb/s."""
            value = str(given.get(name) or 1000)
            if value not in {str(s) for s in PORT_SPEEDS}:
                raise ValueError("Choose a speed from the list.")
            return int(value)

        host = str(given.get("host") or "").strip()
        if host and not HOST.match(host):
            raise ValueError(f"'{host}' isn't an address. Use something like 192.168.1.30, or leave it empty.")
        make, model = self._short_text(given.get("make"), "make", 40, needed=False), self._short_text(given.get("model"), "model", 40, needed=False)
        entry = {"id": ident or "s-" + secrets.token_hex(4), "name": self._short_text(given.get("name") or f"{make} {model}", "name", 60), "make": make, "model": model,
                 "ports": count("ports", "The number of ports", 1, 96), "speed": speed("speed"),
                 "uplinks": count("uplinks", "The number of uplinks", 0, 16), "uplink_speed": speed("uplink_speed"), "poe": bool(given.get("poe")), "host": host}
        if old is None and len(told) >= MAX_SWITCHES:
            raise ValueError(f"You can add up to {MAX_SWITCHES} switches by hand.")
        told[:] = [entry if s["id"] == ident else s for s in told] if old else [*told, entry]
        self.save()
        return entry

    def name_on_port(self, name, switch_id: str, port: str = "") -> dict:
        """Say what's plugged into a switch, by name, for something Box Beacon can't see. "" when you don't know which port."""
        named, port = self.values["switches"]["named"], self._port(port)
        entry = {"id": "n-" + secrets.token_hex(4), "name": self._short_text(name, "name", 60), "on": switch_id, "port": port}
        if len(named) >= MAX_NAMED:
            raise ValueError(f"That's {MAX_NAMED} names already. Remove one you don't need first.")
        # One name to a port: a new one takes the place of the old.
        named[:] = [n for n in named if not port or (n["on"], n["port"]) != (switch_id, port)] + [entry]
        self.save()
        return entry

    def move_named(self, ident: str, port: str | None) -> bool:
        """Put a name on another port, or take it away with None. True if it was there."""
        named = self.values["switches"]["named"]
        entry = next((n for n in named if n["id"] == ident), None)
        if entry is None:
            return False
        if port is None:
            named.remove(entry)
        else:
            entry["port"] = self._port(port)
            named[:] = [n for n in named if n is entry or not entry["port"] or (n["on"], n["port"]) != (entry["on"], entry["port"])]
        self.save()
        return True

    def set_way_out(self, switch_id: str, port: str) -> None:
        """Which port of a switch added by hand its own cable goes into. "" when you don't know."""
        self.values["switches"]["way_out"].pop(switch_id, None)
        if port := self._port(port):
            self.values["switches"]["way_out"][switch_id] = port
        self.save()

    @staticmethod
    def _port(port) -> str:
        """A port's number, as it's printed on the front."""
        port = str(port or "").strip()
        if not re.fullmatch(r"[\w/.-]{0,12}", port):
            raise ValueError("The port is the number printed beside it, e.g. 23.")
        return port

    def not_a_switch(self, place: str) -> None:
        """Several devices on this port ("switch id|port") are fine: there's no hidden switch there."""
        places = self.values["switches"]["not_switches"]
        if place not in places:
            places[:] = [*places, place][-500:]
            self.save()

    # ------------------------------------------------------------ the Updates page
    def skip_patch(self, key: str, skip: bool) -> None:
        """Leave a line out until there's something newer, or bring it back. Only the newest 500 are kept."""
        skipped = self.values["patches"]["skipped"]
        skipped.pop(key, None)
        if skip:
            skipped[key] = time.time()
        self.values["patches"]["skipped"] = dict(list(skipped.items())[-500:])
        self.save()

    def looked_at(self, device_id: str, looked: bool) -> None:
        """A person has looked for updates on something that can't say for itself."""
        when = self.values["patches"]["looked"]
        when.pop(device_id, None)
        if looked:
            when[device_id] = time.time()
        self.save()

    # ------------------------------------------------------------ battery backups
    def add_ups(self, found: dict, name: str, wanted: bool = False) -> bool:
        """Watch a UPS that was found. False if it's known already, or a person removed it. `wanted` is for one they're asking for again."""
        ups, place = self.values["ups"], f"{found['host']}|{found['ups'] if found['how'] == 'nut' else 'snmp'}"
        if any((u["host"], u["how"], u["ups"]) == (found["host"], found["how"], found["ups"]) for u in ups["watch"]) or len(ups["watch"]) >= 20:
            return False
        if place in ups["not"]:
            if not wanted:
                return False
            ups["not"].remove(place)
        ups["watch"].append({"id": "u-" + secrets.token_hex(4), **found, "name": found["name"] or name})
        self.save()
        return True

    def remove_ups(self, ident: str) -> bool:
        """Stop watching a UPS, and don't find it again. True if it was there."""
        ups = self.values["ups"]
        gone = next((u for u in ups["watch"] if u["id"] == ident), None)
        if gone:
            ups["watch"].remove(gone)
            ups["not"] = [*ups["not"], f"{gone['host']}|{gone['ups'] if gone['how'] == 'nut' else 'snmp'}"][-100:]
            self.save()
        return bool(gone)

    # ------------------------------------------------------------ the internet record
    def set_internet(self, given: dict) -> None:
        """Save how often to test the speed, and what the provider promised. Anything left out stays as it is."""
        from .internet import TESTS_A_DAY

        new = {**self.values["internet"], **{name: given[name] for name in ("on", "tests_a_day", "provider", "promised_down", "promised_up") if name in given}}
        if str(new["tests_a_day"]) not in map(str, TESTS_A_DAY):
            raise ValueError("Choose how many times a day to test the speed from the list.")
        for name in ("promised_down", "promised_up"):
            text = str(new[name] if new[name] is not None else "").strip()
            try:
                new[name] = round(float(text), 1) if text else None
            except ValueError:
                new[name] = -1
            if new[name] is not None and not 0.1 <= new[name] <= 100_000:  # also refuses "nan"
                raise ValueError("Type the speed your provider promised in Mb/s, e.g. 500, or leave it empty.")
        self.values["internet"] = {**new, "on": bool(new["on"]), "tests_a_day": int(new["tests_a_day"]), "provider": self._short_text(new["provider"], "provider's name", 60, needed=False)}
        self.save()

    # ------------------------------------------------------------ cloud connections
    def save_cloud(self, given: dict) -> dict:
        """Add an Azure or AWS connection, or change the one with the same id. Empty secret boxes keep what was saved."""
        from .entra import TENANT_ID

        connections = self.values["cloud"]["connections"]
        old = next((c for c in connections if c["id"] == given.get("id")), None)
        if given.get("id") and not old:
            raise ValueError("That connection isn't there any more. Someone may have removed it.")
        text = lambda name: str(given.get(name) or "").strip()  # noqa: E731
        kind = old["kind"] if old else text("kind")
        if kind not in ("azure", "aws"):
            raise ValueError("Choose Azure or AWS.")
        name = text("name") or {"azure": "Azure", "aws": "AWS"}[kind]
        if len(name) > 60 or re.search(r"[\x00-\x1f<>]", name):
            raise ValueError("Give it a name of up to 60 characters, e.g. Company Azure.")
        if any(c["name"].casefold() == name.casefold() and c is not old for c in connections):
            raise ValueError(f"There's already a connection called {name}. Choose another name.")
        new = {"id": old["id"] if old else "c-" + secrets.token_hex(4), "kind": kind, "name": name,
               "storage": bool(given.get("storage")), "costs": bool(given.get("costs")), "budget": self._check_budget(given.get("budget"))}
        if not new["storage"] and not new["costs"]:
            raise ValueError("Tick storage, costs or both.")
        if kind == "azure":
            new.update(tenant=text("tenant").lower(), client_id=text("client_id").lower(), secret=text("secret"))
            if not TENANT_ID.match(new["tenant"]) or not TENANT_ID.match(new["client_id"]):
                raise ValueError("The tenant ID and application ID each look like 1a2b3c4d-1234-... (36 characters). Copy them "
                                 "from the app registration's Overview page.")
            new["secret"] = new["secret"] or self._known_secret(new["client_id"], old)
            if not new["secret"]:
                raise ValueError("Paste the client secret's Value (not its Secret ID) from Certificates & secrets.")
        else:
            new.update(access_key=text("access_key"), secret_key=text("secret_key"))
            if new["access_key"].startswith("ASIA"):
                raise ValueError("That's a temporary key, which stops working within hours. Make an access key for an IAM user instead: it starts with AKIA.")
            if not AWS_KEY.match(new["access_key"]):
                raise ValueError("The access key ID starts with AKIA and has 20 characters. Copy it from the user's Security credentials in IAM.")
            if not new["secret_key"] and old and old["access_key"] == new["access_key"]:
                new["secret_key"] = old["secret_key"]
            if not re.fullmatch(r"[A-Za-z0-9/+=]{30,200}", new["secret_key"]):
                raise ValueError("Paste the whole secret access key. AWS only shows it once; if it's lost, make a new key.")
        if old:
            connections[connections.index(old)] = new
        elif len(connections) >= MAX_CLOUDS:
            raise ValueError(f"You can have up to {MAX_CLOUDS} cloud connections.")
        else:
            connections.append(new)
        self.save()
        return new

    def _known_secret(self, client_id: str, old: dict | None) -> str:
        """The secret already saved for an Azure app: on this connection, or for signing in or email, if they use the same app."""
        for place in (old, self.values["entra"], self.values["email"]):
            if place and place.get("client_id") == client_id and place.get("secret"):
                return place["secret"]
        return ""

    @staticmethod
    def _check_budget(given) -> float | None:
        """A monthly budget typed into Settings, or None for no budget."""
        if given in (None, ""):
            return None
        try:
            amount = float(str(given).replace(",", "").strip())
        except ValueError:
            amount = -1
        if not 1 <= amount <= 10_000_000:  # also refuses "nan", which is neither above nor below anything
            raise ValueError("Type the budget as a number, e.g. 200, or leave it empty for no budget.")
        return round(amount, 2)

    def set_cloud_budget(self, connection_id: str, budget) -> None:
        """Change only the budget, from the Costs page."""
        self.cloud_connection(connection_id)["budget"] = self._check_budget(budget)
        self.save()

    def cloud_connection(self, connection_id: str) -> dict:
        """One cloud connection by its id."""
        found = next((c for c in self.values["cloud"]["connections"] if c["id"] == connection_id), None)
        if not found:
            raise ValueError("That connection isn't there any more.")
        return found

    def remove_cloud(self, connection_id: str) -> None:
        """Forget a cloud connection, keys included."""
        self.values["cloud"]["connections"].remove(self.cloud_connection(connection_id))
        self.save()

    def cloud_view(self) -> list[dict]:
        """The cloud connections for the browser: secrets replaced by whether one is saved."""
        views = []
        for connection in self.values["cloud"]["connections"]:
            view = dict(connection)
            view["secret_saved"] = bool(view.pop("secret" if view["kind"] == "azure" else "secret_key"))
            views.append(view)
        return views

    def backup_markdown(self, version: str, made_at: float, from_config: dict, names: dict | None = None,
                        people: list[dict] | None = None, new_people: str = "reader") -> str:
        """A readable record of every setting, for keeping somewhere safe. Never includes a secret.

        Passwords, API keys and tokens are left out on purpose: the file only says
        whether one is saved, so it is safe to email or print. `from_config`
        lists what config.yaml watches as well (names and addresses only).
        `people` is the list from Users and roles, which is kept in a file of its own.
        """
        def cell(value) -> str:
            """Make any text safe inside a Markdown table cell."""
            return str(value).replace("|", "\\|").replace("\n", " ").strip() or "–"

        def saved(flag: bool) -> str:
            return "saved on the Box Beacon machine (not in this file)" if flag else "not set"

        when = time.strftime("%d %B %Y at %H:%M", time.localtime(made_at))
        unifi, ha, qnap = self.values["unifi"], self.values["homeassistant"], self.values["qnap"]
        lines = [
            "# Box Beacon settings",
            "",
            f"Made on {when} from Box Beacon v{version}.",
            "",
            "Passwords, API keys and tokens are **never** included. To rebuild from this file,",
            "type the settings below into Settings again and add the secrets from where you keep them.",
            "",
            "## Updates",
            "",
            f"- Install new versions automatically: **{'on' if self.values['auto_update'] else 'off'}**",
            f"- Let agents update themselves: **{'on' if self.values['agent_updates'] else 'off'}**",
            "",
            "## UniFi network",
            "",
        ]
        if unifi["url"]:
            method = "API key" if unifi["api_key"] else "username and password"
            lines += [
                "| Setting | Value |", "| --- | --- |",
                f"| Address | {cell(unifi['url'])} |",
                f"| Signs in with | {method} |",
                *([f"| Username | {cell(unifi['username'])} |"] if unifi["username"] else []),
                f"| {'API key' if unifi['api_key'] else 'Password'} | {saved(True)} |",
                f"| Site | {cell(unifi['site'])} |",
            ]
        else:
            lines.append("Not set up in Settings.")
        lines += ["", "## Home Assistant", ""]
        if ha["url"]:
            lines += ["| Setting | Value |", "| --- | --- |",
                      f"| Address | {cell(ha['url'])} |", f"| Token | {saved(bool(ha['token']))} |",
                      f"| Unavailable entities | amber at {ha['unavailable'][0]}, red at {ha['unavailable'][1]} |",
                      f"| Errors in the log (last hour) | amber at {ha['errors'][0]}, red at {ha['errors'][1]} |",
                      f"| Pending updates | {'show as a warning' if ha['warn_on_updates'] else 'shown, not a warning'} |",
                      f"| Ignored entities | {cell(', '.join(ha['ignore'])) if ha['ignore'] else 'none'} |"]
        else:
            lines.append("Not set up in Settings.")
        lines += ["", "## QNAP storage", ""]
        if qnap["devices"]:
            lines += [f"- Username: **{cell(qnap['username'])}**", f"- Password: {saved(bool(qnap['password']))}", "",
                      "| Name | IP address | Port | Connection |", "| --- | --- | --- | --- |"]
            lines += [f"| {cell(d['name'])} | {cell(d['host'])} | {d['port']} | {'https' if d['ssl'] else 'http'} |"
                      for d in qnap["devices"]]
        else:
            lines.append("Not set up in Settings.")
        lines += ["", "## Device types", ""]
        chosen, rules = self.values["device_types"]["assign"], self.values["device_types"]["rules"]
        if chosen or rules or self.values["device_types"].get("short"):
            if rules:
                lines += ["Your rules, first match wins:", "", "| Looks at | For | Goes in |", "| --- | --- | --- |"]
                lines += [f"| {cell(r['field'].replace('_', ' '))} | {cell(r['value'])} | {cell(r['type'])} |" for r in rules]
                lines.append("")
            if chosen:
                lines += ["Types you chose:", "", "| Device | Type |", "| --- | --- |"]
                lines += [f"| {cell((names or {}).get(dev_id, dev_id))} | {cell(t)} |" for dev_id, t in chosen.items()]
        shorts = self.values["device_types"].get("short", {})
        if shorts:
            lines += ["", "Short names you chose for the bubbles:", "", "| Device | Short name |", "| --- | --- |"]
            lines += [f"| {cell((names or {}).get(dev_id, dev_id))} | {cell(t)} |" for dev_id, t in shorts.items()]
        if not (chosen or rules or shorts):
            lines.append("Everything is sorted automatically.")
        lines += ["", "## Wall screen", "",
                  f"- Wall screen: **{'on' if self.values['wall']['enabled'] else 'off'}**",
                  f"- Its name: {cell(self.values['wall']['name'] or 'the one screens use')}",
                  f"- Pages allowed to show the wall screen: {cell(', '.join(self.values['wall']['frame_from']) or 'none')}",
                  f"- Take turns with the building: **{'on' if self.values['wall']['building'] else 'off'}**",
                  "- Its secret address is not in this file: after a rebuild, switch it on and use the new address."]
        https, entra = self.values["https"], self.values["entra"]
        lines += ["", "## Sign-in on site", "",
                  f"- Local HTTPS address: **{'on' if https['enabled'] else 'off'}**",
                  f"- Addresses: {cell(', '.join(https['addresses']) or 'none')}",
                  f"- Certificate: {'your own, read from its files when Box Beacon starts' if https['own'] else 'made by Box Beacon'}",
                  f"- Microsoft Entra sign-in: **{'on' if entra['enabled'] else 'off'}**",
                  f"- Tenant ID: {cell(entra['tenant'] or 'not set')}",
                  f"- Client ID: {cell(entra['client_id'] or 'not set')}",
                  f"- Client secret: {saved(bool(entra['secret']))}",
                  f"- Who may sign in: {cell(', '.join(entra['allowed']) or 'anyone in the organisation')}",
                  "- No certificate is in this file. " + ("Copy your own back to where it was." if https["own"] else
                                                          "A rebuilt Box Beacon makes a new one, which devices need to trust again.")]
        lines += ["", "## Users and roles", ""]
        if people:
            lines += ["| Name | Email | Role | Password |", "| --- | --- | --- | --- |"]
            lines += [f"| {cell(p['name'])} | {cell(p['email'])} | {cell(p['role'])} | {saved(p['has_password'])} |" for p in people]
            lines += ["", f"- Someone let in by Microsoft or Cloudflare who isn't listed: {'a Reader' if new_people == 'reader' else 'refused'}"]
        else:
            lines.append("Nobody has been added: everyone who can sign in is an admin.")
        lines += self._backup_newer(cell, saved, names or {})
        extra = [f"- {kind}: {cell(item)}" for kind, items in from_config.items() for item in items]
        if extra:
            lines += ["", "## Also in config.yaml", "",
                      "These are set in the `config.yaml` file on the Box Beacon machine, not in Settings:", "", *extra]
        return "\n".join(lines) + "\n"

    def _backup_newer(self, cell, saved, names: dict) -> list[str]:
        """The backup file's parts for history, email, maintenance, certificates, the scan, simple checks, cloud, switches and the building."""
        from .maintenance import in_words

        history, email, certs = self.values["history"], self.values["email"], self.values["certificates"]
        lines = ["", "## History", "",
                 f"- Every reading: {history['days']} days, using no more than {history['max_gb']} GB",
                 f"- Then one average a day: {'for ' + str(history['daily_days']) + ' days' if history['daily'] else 'off'}",
                 f"- Errors, events and issues: {history['event_days']} days",
                 "", "## Alerts", "", f"- Say when something new joins the network: **{'on' if self.values['alerts']['new_devices'] else 'off'}**",
                 f"- Tell the backup when nobody has responded after {self.values['alerts']['nobody_after']} minutes",
                 f"- Address of this Box Beacon: {cell(self.link() or 'not set')}"]
        gets = {"all": "everything", "critical": "critical and down", "down": "down only", "backup": "only if nobody responds", "none": "no alerts"}
        ways = {"phone": "a phone", "teams": "Microsoft Teams", "slack": "Slack", "webhook": "a webhook"}
        lines += [f"- {cell(c['name'])}: {ways[c['kind']]}, {gets[c['gets']]}{'' if c['on'] else ', switched off'}. Its address: {saved(True)}" for c in self.values["alerts"]["channels"]]
        lines += [f"- Email alerts: **{'on' if email['enabled'] else 'off'}**"]
        if email["from"]:
            lines += [f"- Send from: {cell(email['from'])}"]
            lines += ([f"- With: Microsoft 365, tenant {cell(email['tenant'])}, application {cell(email['client_id'])}",
                       f"- Client secret: {saved(bool(email['secret']))}"] if email["how"] == "m365" else
                      [f"- With: {cell(email['host'])}, port {email['port']}, username {cell(email['username'] or 'none')}",
                       f"- Password: {saved(bool(email['password']))}"])
            lines += [f"- Emails: {cell(p['email'])} ({gets[p['gets']]}{', and the weekly report' if p.get('weekly') else ''})" for p in email["recipients"]]
        lines += ["", "## Maintenance windows", ""]
        for window in self.values["maintenance"]["windows"]:
            covers = ", ".join("everything" if t["kind"] == "all" else f"all of {t['id']}" if t["kind"] == "area"
                               else names.get(t["id"], t["id"]) for t in window["targets"])
            lines.append(f"- {cell(window['name'])}: {in_words(window)}. Covers {cell(covers)}")
        if not self.values["maintenance"]["windows"]:
            lines.append("None planned.")
        lines += ["", "## Certificates", "", f"- Amber at {certs['amber']} days left, red at {certs['red']}"]
        lines += [f"- {cell(site['name'])}: {cell(site['host'])}, port {site['port']}" for site in certs["sites"]]
        scan, checks = self.values["scan"], self.values["watch"]["checks"]
        lines += ["", "## Network scan and simple checks", "",
                  f"- Hourly scan: **{'on' if scan['auto'] else 'off'}**", f"- Networks: {cell(', '.join(scan['networks']) or 'none')}"]
        lines += [f"- {cell(c['name'])}: " + (cell(c["url"]) if c.get("url") else
                                             f"{cell(c['host'])}, port {c['port']}" if c.get("port") else f"{cell(c['host'])}, ping")
                  for c in checks]
        internet = self.values["internet"]
        lines += ["", "## Internet", "", f"- Dropouts recorded: **{'on' if internet['on'] else 'off'}**", f"- Speed tests a day: {internet['tests_a_day'] or 'none'}",
                  f"- Provider: {cell(internet['provider'] or 'not given')}, promised {internet['promised_down'] or '–'} Mb/s down and {internet['promised_up'] or '–'} up"]
        if self.values["ups"]["watch"]:
            lines += ["", "## Battery backups", ""] + [f"- {cell(u['name'])}: {cell(u['host'])}, asked with {'NUT' if u['how'] == 'nut' else 'SNMP'}" for u in self.values["ups"]["watch"]]
        lines += ["", "## Cloud", ""]
        for c in self.values["cloud"]["connections"]:
            reads = " and ".join(part for part in ("storage", "costs") if c[part])
            login = (f"tenant {cell(c['tenant'])}, application {cell(c['client_id'])}, client secret {saved(bool(c['secret']))}" if c["kind"] == "azure"
                     else f"access key {cell(c['access_key'])}, secret access key {saved(bool(c['secret_key']))}")
            lines.append(f"- {cell(c['name'])} ({'Azure' if c['kind'] == 'azure' else 'AWS'}): reads {reads}, monthly budget {c['budget'] or 'none'}; {login}")
        if not self.values["cloud"]["connections"]:
            lines.append("Not set up.")
        switches, behind, ports = self.values["switches"], self.values["behind"]["set"], self.values["behind"]["ports"]
        if switches["watch"] or switches["told"]:
            lines += ["", "## Switches", "", f"- Read-only name: {saved(bool(switches['snmp']))}{f", with {len(switches['also'])} more to try" if switches['also'] else ""}"]
            lines += [f"- {cell(s['name'] or names.get('switch:' + s['id'], s['host']))}: {cell(s['host'])}, answers questions" for s in switches["watch"]]
            lines += [f"- {cell(s['name'])}: {cell(' '.join(filter(None, (s['make'], s['model']))) or 'make not given')}, {s['ports']} ports at {s['speed']} Mb/s"
                      + (f" and {s['uplinks']} uplinks at {s['uplink_speed']} Mb/s" if s["uplinks"] else "") + (", with PoE" if s["poe"] else "") + ", added by hand"
                      for s in switches["told"]]
        if behind:
            lines += ["", "## Connected through", ""]
            lines += [f"- {cell(names.get(d, d))}: {cell(names.get(p, p))}" + (f", port {cell(ports[d])}" if d in ports else "") for d, p in behind.items()]
        smart, floors = self.values["smart"], self.values["building"]["floors"]
        lines += ["", "## Smart things", "", f"- Read their names and what's on: **{'on' if smart['on'] else 'off'}**"]
        lines += [f"- {name}: {saved(True)}" for name, has in (("Meross key", smart["meross"].get("key")), ("Philips Hue key", smart["hue"].get("bridges")), ("TP-Link sign-in, scrambled", smart["tplink"])) if has]
        if floors:
            lines += ["", "## Building", "", "Where each room starts, across and down, and its size, in squares:", ""]
            lines += [f"- {cell(f['name'])}, {f['scale']} m to a square: " + (", ".join(f"{cell(r['name'])} ({r['x']:g}, {r['y']:g}, {r['w']:g} by {r['h']:g})" for r in f["rooms"]) or "no rooms") for f in floors]
        return lines

    def connection_entries(self) -> list[tuple[str, dict]]:
        """UniFi and Home Assistant from Settings, in the same shape as config.yaml entries."""
        entries = []
        unifi = self.values["unifi"]
        if unifi["url"]:
            entries.append(("unifi", {"name": "UniFi", "url": unifi["url"], "api_key": unifi["api_key"],
                                      "username": unifi["username"], "password": unifi["password"],
                                      "site": unifi["site"], "verify_ssl": False, "unifi_os": "auto"}))
        ha = self.values["homeassistant"]
        if ha["url"]:
            entries.append(("homeassistant", {"name": "Home Assistant", "url": ha["url"], "token": ha["token"],
                                              "verify_ssl": False, "unavailable": ha["unavailable"],
                                              "errors": ha["errors"], "warn_on_updates": ha["warn_on_updates"],
                                              "ignore_entities": ha["ignore"]}))
        return entries

    # ------------------------------------------------------------ QNAP storage
    def set_qnaps(self, username: str, password: str, devices: list) -> None:
        """Check and save the QNAP login and addresses from the Settings window.

        A blank password keeps the one already saved, for the addresses it was
        saved for. Raises ValueError with a message saying what to fix; nothing
        is saved if anything is wrong.
        """
        username = str(username or "").strip()
        password = str(password or "")
        if not isinstance(devices, list) or len(devices) > MAX_QNAPS:
            raise ValueError(f"Add up to {MAX_QNAPS} NAS addresses.")
        cleaned, seen = [], set()
        for row in [r for r in devices if isinstance(r, dict)]:
            address = str(row.get("address", "")).strip()
            if not address:
                continue  # an empty row is simply ignored
            parsed = parse_address(address)
            key = (parsed["host"].lower(), parsed["port"])
            name = str(row.get("name", "")).strip()[:60] or f"QNAP {parsed['host']}"
            if key in seen or name.lower() in seen:
                raise ValueError(f"{address if key in seen else name} is in the list twice.")
            seen.update({key, name.lower()})
            cleaned.append({"name": name, "address": address, **parsed})
        if cleaned and not username:
            raise ValueError("Enter the QNAP username.")
        old = self.values["qnap"]
        if cleaned and not (password or old["password"]):
            raise ValueError("Enter the QNAP password.")
        if not password and {d["host"].lower() for d in cleaned} - {d["host"].lower() for d in old["devices"]}:
            raise ValueError("There's a new address in the list, so type the QNAP password again. A saved one is only ever sent to the addresses it was saved for.")
        self.values["qnap"] = {
            "username": username,
            "password": password or old["password"],
            "devices": cleaned,
        }
        self.save()

    def qnap_entries(self) -> list[dict]:
        """The QNAPs from Settings, in the same shape as a qnap: entry in config.yaml."""
        q = self.values["qnap"]
        return [
            {"name": d["name"], "host": d["host"], "port": d["port"], "ssl": d["ssl"], "verify_ssl": False,
             "username": q["username"], "password": q["password"]}
            for d in q["devices"]
        ]

    # ------------------------------------------------------------ the updater
    def instructions(self, current_version: str) -> dict:
        """What the updater should do on this visit."""
        return {
            "version": current_version,
            "auto_update": self.values["auto_update"],
            "check_now": self.values["check_requested"],
            "update_now": self.values["update_requested"],
        }

    def record_report(self, report: dict, now: float | None = None) -> None:
        """Save what the updater found and did, and clear the requests it has dealt with."""
        # Keep only the fields we expect, as plain short text, whatever was sent.
        clean = {k: str(report[k])[:500] for k in ("latest", "latest_url", "state", "message", "step_name") if report.get(k)}
        # Times and step numbers for the progress bar: only real numbers are kept.
        for key in ("checked_at", "step", "steps", "started_at", "step_started_at", "build_estimate"):
            if isinstance(report.get(key), (int, float)) and not isinstance(report.get(key), bool) and math.isfinite(report[key]):
                clean[key] = float(report[key])
        clean["seen_at"] = time.time() if now is None else now
        self.values["updater"] = {**self.values["updater"], **clean}
        if report.get("checked_at"):
            self.values["check_requested"] = False
        if report.get("state") in ("updated", "failed", "blocked", "up_to_date"):
            self.values["update_requested"] = False
        self.save()
