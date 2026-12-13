"""
Settings you can change from the dashboard, kept between restarts.

What it does:
    Holds the choices made on the Settings window: whether updates install
    themselves, and the QNAP storage to watch (one login, any number of
    addresses). Also what the updater last reported, and the "check now" /
    "update now" requests waiting for it. Everything is saved to
    settings.json in the data folder, so it survives restarts and updates.

    The QNAP password is kept in that file (readable only by Box Beacon) and
    is never sent back to the browser: the Settings window only learns
    whether one has been saved.

What uses it:
    app/main.py - the Settings window's API and the updater's API.

What it needs:
    A data folder it can write to (BOXBEACON_DATA_DIR, /data in Docker).
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

# If the updater has not been in touch for this long, the Settings window
# says it is not running. It normally checks in every 5 minutes.
UPDATER_SILENT_AFTER_SECONDS = 20 * 60

DEFAULTS = {
    "auto_update": True,  # install new versions automatically
    "check_requested": False,  # someone pressed "Check now"
    "update_requested": False,  # someone pressed "Update now"
    "updater": {},  # the updater's last report
    "qnap": {"username": "", "password": "", "devices": []},  # QNAPs added in Settings
}

MAX_QNAPS = 20
# A NAS address: an IP address or a name, optionally with http:// or https://
# in front and :port after, e.g. 192.168.10.20, nas.local:8080, https://10.0.0.5:5001
ADDRESS = re.compile(r"^(?:(https?)://)?([A-Za-z0-9][A-Za-z0-9.-]{0,252})(?::(\d{1,5}))?/?$")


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
                self.values.update({k: v for k, v in saved.items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass  # first run, or an unreadable file: the defaults are safe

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
        }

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
