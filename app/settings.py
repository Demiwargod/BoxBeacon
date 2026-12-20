"""
Settings you can change from the dashboard, kept between restarts.

What it does:
    Holds the choices made on the Settings window: whether updates install
    themselves, and what to watch: the UniFi network, Home Assistant, and QNAP
    storage (one login, any number of addresses), device types, the wall
    screen (on or off, and the secret part of its address), and sign-in on
    site (the local HTTPS address and Microsoft Entra). Anything set up here takes
    the place of the same kind of entry in config.yaml. Also what the updater last reported, and the "check now" /
    "update now" requests waiting for it. Everything is saved to
    settings.json in the data folder, so it survives restarts and updates.

    Passwords, keys and tokens are kept in that file (readable only by Box
    Beacon) and are never sent back to the browser: the Settings window only
    learns whether one has been saved.

What uses it:
    app/main.py - the Settings window's API and the updater's API.

What it needs:
    A data folder it can write to (BOXBEACON_DATA_DIR, /data in Docker).
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

from .wall import MAX_FRAME_HOSTS, check_frame_host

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
    # Settings → Device types: a type chosen for a device (device id -> type), and your own rules.
    "device_types": {"assign": {}, "rules": [], "short": {}},
    # Settings → Wall screen: off until switched on; the secret part of its address (see app/wall.py).
    "wall": {"enabled": False, "secret": "", "frame_from": []},
    # Settings → Sign-in on site: the local HTTPS address (app/local_tls.py) and Microsoft Entra (app/entra.py).
    "https": {"enabled": False, "addresses": []},
    "entra": {"enabled": False, "tenant": "", "client_id": "", "secret": "", "allowed": []},
}

MAX_IGNORE_PATTERNS = 200
# An entity pattern: lower-case letters, numbers, _ and . with * or ? as wildcards, e.g. sensor.*_battery
ENTITY_PATTERN = re.compile(r"^[a-z0-9_.*?]{1,255}$")

# The secret fields of each connection: never sent to the browser, and kept if left empty.
SECRETS = {"unifi": ("api_key", "password"), "homeassistant": ("token",)}

MAX_QNAPS = 20
# A NAS address: an IP address or a name, optionally with http:// or https://
# in front and :port after, e.g. 192.168.10.20, nas.local:8080, https://10.0.0.5:5001
ADDRESS = re.compile(r"^(?:(https?)://)?([A-Za-z0-9][A-Za-z0-9.-]{0,252})(?::(\d{1,5}))?/?$")


def check_web_address(text: str, example: str) -> str:
    """Check a web address such as https://192.168.10.5:11443 and return it tidied up.

    Raises ValueError saying what is wrong, with an example of a good one.
    """
    text = str(text or "").strip().rstrip("/")
    parts = urlsplit(text)
    try:
        port_ok = parts.port is None or 1 <= parts.port <= 65535
    except ValueError:  # a port that is not a number, or too big
        port_ok = False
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
        raise ValueError(f"'{text.strip()}' is not an address. Use something like 192.168.10.20 or 192.168.10.20:8080.")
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
    return tuple(int(p) if p.isdigit() else 0 for p in parts)


class Settings:
    """The dashboard's settings, read from and written to settings.json."""

    def __init__(self, data_dir: str | Path):
        """Load settings.json from the data folder, or start with the defaults."""
        self.path = Path(data_dir) / "settings.json"
        self.values = json.loads(json.dumps(DEFAULTS))  # a fresh copy, never the shared defaults
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                for key, value in saved.items():
                    if key not in DEFAULTS:
                        continue
                    # For grouped settings, fill in anything added since the file was saved.
                    if isinstance(DEFAULTS[key], dict) and isinstance(value, dict):
                        value = {**self.values[key], **value}
                    self.values[key] = value
        except (OSError, ValueError):
            pass  # first run, or an unreadable file: the defaults are safe
        self.rename_old_types()

    def rename_old_types(self) -> None:
        """Bring settings saved by older versions up to date: the "smarthome" type is now "automation"."""
        types = self.values["device_types"]
        types["assign"] = {dev: ("automation" if t == "smarthome" else t) for dev, t in types["assign"].items()}
        for rule in types["rules"]:
            if rule.get("type") == "smarthome":
                rule["type"] = "automation"

    def save(self) -> None:
        """Write the settings to disk, via a temporary file so a power cut cannot half-write them."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.values, indent=2), encoding="utf-8")
        os.chmod(temporary, 0o600)  # it holds the QNAP password: only Box Beacon may read it
        temporary.replace(self.path)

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
        """Check and save the UniFi connection. Empty key or password boxes keep what was saved.

        Sign-in is either an API key, or a username and password: whichever is
        filled in now wins, and the other kind is cleared so it cannot linger.
        """
        url = check_web_address(url, "https://192.168.10.5:11443")
        old = self.values["unifi"]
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

        An empty token box keeps the saved one. Limits, the updates choice and
        the ignore list keep their current values when not given.
        """
        old = self.values["homeassistant"]
        url = check_web_address(url, "http://192.168.10.101:8123")
        token = str(token or "").strip() or old["token"]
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

    def add_type_rule(self, field: str, value: str, type_key: str, fields: dict, types: dict, limit: int) -> None:
        """Add one of your own rules, e.g. name contains "cam" goes in Cameras."""
        value = str(value or "").strip()
        rules = self.values["device_types"]["rules"]
        if field not in fields:
            raise ValueError("Choose what the rule looks at: the name or the address.")
        if not 1 <= len(value) <= 60:
            raise ValueError("Type 1 to 60 characters for the rule to look for, e.g. cam or 192.168.20.")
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

        Each entry is tidied by check_frame_host(); a bad one raises ValueError and nothing is saved.
        """
        if not isinstance(hosts, list):
            raise ValueError("Send a list of addresses.")
        tidy = []
        for host in hosts:
            if str(host or "").strip():
                checked = check_frame_host(host)
                if checked not in tidy:
                    tidy.append(checked)
        if len(tidy) > MAX_FRAME_HOSTS:
            raise ValueError(f"Up to {MAX_FRAME_HOSTS} addresses can show the wall screen.")
        self.values["wall"]["frame_from"] = tidy
        self.save()
        return tidy

    def wall_secret(self) -> str:
        """The secret part of the wall screen's address, or "" while the wall screen is off."""
        wall = self.values["wall"]
        return wall["secret"] if wall["enabled"] else ""

    # ------------------------------------------------------------ sign-in on site
    def set_https(self, on: bool, addresses) -> None:
        """Switch the local HTTPS address on or off, for the addresses people type to reach Box Beacon."""
        from .local_tls import check_addresses

        https = self.values["https"]
        if on or addresses:
            https["addresses"] = check_addresses(addresses if addresses is not None else https["addresses"])
        https["enabled"] = bool(on)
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

    def backup_markdown(self, version: str, made_at: float, from_config: dict, names: dict | None = None) -> str:
        """A readable record of every setting, for keeping somewhere safe. Never includes a secret.

        Passwords, API keys and tokens are left out on purpose: the file only says
        whether one is saved, so it is safe to email or print. `from_config`
        lists what config.yaml watches as well (names and addresses only).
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
        else:
            lines.append("Everything is sorted automatically.")
        lines += ["", "## Wall screen", "",
                  f"- Wall screen: **{'on' if self.values['wall']['enabled'] else 'off'}**",
                  f"- Pages allowed to show the wall screen: {cell(', '.join(self.values['wall']['frame_from']) or 'none')}",
                  "- Its secret address is not in this file: after a rebuild, switch it on and use the new address."]
        https, entra = self.values["https"], self.values["entra"]
        lines += ["", "## Sign-in on site", "",
                  f"- Local HTTPS address: **{'on' if https['enabled'] else 'off'}**",
                  f"- Addresses: {cell(', '.join(https['addresses']) or 'none')}",
                  f"- Microsoft Entra sign-in: **{'on' if entra['enabled'] else 'off'}**",
                  f"- Tenant ID: {cell(entra['tenant'] or 'not set')}",
                  f"- Client ID: {cell(entra['client_id'] or 'not set')}",
                  f"- Client secret: {saved(bool(entra['secret']))}",
                  f"- Who may sign in: {cell(', '.join(entra['allowed']) or 'anyone in the organisation')}",
                  "- The local certificate is not in this file: a rebuilt Box Beacon makes a new one, "
                  "which devices need to trust again."]
        extra = [f"- {kind}: {cell(item)}" for kind, items in from_config.items() for item in items]
        if extra:
            lines += ["", "## Also in config.yaml", "",
                      "These are set in the `config.yaml` file on the Box Beacon machine, not in Settings:", "", *extra]
        return "\n".join(lines) + "\n"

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

        A blank password keeps the one already saved. Raises ValueError with a
        message saying what to fix; nothing is saved if anything is wrong.
        """
        username = str(username or "").strip()
        password = str(password or "")
        if not isinstance(devices, list) or len(devices) > MAX_QNAPS:
            raise ValueError(f"Add up to {MAX_QNAPS} NAS addresses.")
        cleaned, seen = [], set()
        for row in devices:
            address = str((row or {}).get("address", "")).strip()
            if not address:
                continue  # an empty row is simply ignored
            parsed = parse_address(address)
            key = (parsed["host"].lower(), parsed["port"])
            name = str((row or {}).get("name", "")).strip()[:60] or f"QNAP {parsed['host']}"
            if key in seen or name.lower() in seen:
                raise ValueError(f"{address if key in seen else name} is in the list twice.")
            seen.update({key, name.lower()})
            cleaned.append({"name": name, "address": address, **parsed})
        if cleaned and not username:
            raise ValueError("Enter the QNAP username.")
        if cleaned and not (password or self.values["qnap"]["password"]):
            raise ValueError("Enter the QNAP password.")
        self.values["qnap"] = {
            "username": username,
            "password": password or self.values["qnap"]["password"],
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
            if isinstance(report.get(key), (int, float)) and not isinstance(report.get(key), bool):
                clean[key] = float(report[key])
        clean["seen_at"] = time.time() if now is None else now
        self.values["updater"] = {**self.values["updater"], **clean}
        if report.get("checked_at"):
            self.values["check_requested"] = False
        if report.get("state") in ("updated", "failed", "blocked", "up_to_date"):
            self.values["update_requested"] = False
        self.save()
