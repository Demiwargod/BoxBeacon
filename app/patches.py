"""
What needs an update, across everything Box Beacon watches.

What it does:
    Makes the list behind Maintenance, Updates. Box Beacon never installs
    anything: it says what's waiting, on what, for how long, and how to do it.

    Where each answer comes from:
      * Windows PCs, Macs, Raspberry Pis and Linux machines: their own system
        already knows, and the agent passes it on;
      * UniFi, QNAP and Home Assistant say so themselves;
      * switches say which version they have, and app/firmware.py knows the
        newest for the models on its list;
      * cameras, printers and the like can't say. A person looks, and presses
        "I've looked today".

    Each line has one of five reasons, worst first: security, restart (installed,
    but not finished), update, unknown and ok.

    Something waiting is remembered from the first time it's seen, so the page
    can say for how long. A line can be skipped until there's something newer.

What uses it: app/api_patches.py.
What it needs: the database from app/store.py, app/network.py (what would lose
the network) and app/firmware.py.
"""

from __future__ import annotations

import hashlib
import sqlite3
import time

from .firmware import LISTED_ON, newest_for
from .thresholds import number

ORDER = ("security", "restart", "update", "unknown", "ok")
MOST_NAMES = 40
OLD_NEWS = 14 * 86400        # a machine that hasn't looked for this long can't say it's up to date
LOOK_AGAIN = 90 * 86400      # after three months, "I've looked" has worn off
# Things that can't say which version they have, but do get updates.
CANT_SAY = {"camera": "Camera", "recorder": "Recorder", "printer": "Printer", "router": "Router", "firewall": "Firewall", "ups": "UPS", "switch": "Switch", "wifi": "Access point", "phone": "Desk phone", "storage": "Storage"}
SYSTEMS = {
    "windows": ("Windows update", ["On the PC, open *Settings*, then *Windows Update*.", "Press *Install now*, or *Download and install*.", "Restart it when it asks."]),
    "macos": ("macOS update", ["On the Mac, open *System Settings*, *General*, then *Software Update*.", "Press *Update Now*. It may restart."]),
    "apt": ("package", ["Sign in to the machine and run *sudo apt update*.", "Then run *sudo apt full-upgrade*.", "Restart it if it says so."]),
}


def cut(value, most: int = 120) -> str:
    """Some text from a report, tidied and never too long."""
    return " ".join(str(value or "").split())[:most]


def listed(value) -> list:
    """A list from a report, or an empty one when it's something else."""
    return value if isinstance(value, list) else []


class Patches:
    """The list of what's waiting."""

    def __init__(self, db: sqlite3.Connection, settings, network):
        """`settings` holds what's been skipped and looked at; `network` says what's behind each device."""
        self.db, self.settings, self.network = db, settings, network
        db.execute("CREATE TABLE IF NOT EXISTS patches_seen (device TEXT, name TEXT, at REAL, PRIMARY KEY (device, name))")
        db.commit()

    # ------------------------------------------------------------------ how long it's been waiting
    def waiting_since(self, device_id: str, names: list[str], now: float) -> float:
        """When the oldest of these was first seen waiting. Anything not on the list any more has been installed, so it's forgotten."""
        known = dict(self.db.execute("SELECT name, at FROM patches_seen WHERE device = ?", (device_id,)))
        new, gone = [n for n in names if n not in known], [n for n in known if n not in names]
        if new or gone:
            self.db.executemany("INSERT OR REPLACE INTO patches_seen VALUES (?,?,?)", [(device_id, n, now) for n in new])
            self.db.executemany("DELETE FROM patches_seen WHERE device = ? AND name = ?", [(device_id, n) for n in gone])
            self.db.commit()
        return min((known.get(n, now) for n in names), default=now)

    def first_seen(self, device_id: str, name: str) -> float | None:
        """When an update was first seen waiting on a machine, if it was."""
        row = self.db.execute("SELECT at FROM patches_seen WHERE device = ? AND name = ?", (device_id, name)).fetchone()
        return row[0] if row else None

    def forget(self, device_id: str) -> None:
        """A device has been removed."""
        self.db.execute("DELETE FROM patches_seen WHERE device = ?", (device_id,))
        self.db.commit()

    # ------------------------------------------------------------------ one device at a time
    def rows(self, devices: list[tuple], reports: dict[str, dict], now: float | None = None) -> list[dict]:
        """Every line. `devices` are app/main.py's (device, type, area, ...) rows, and `reports` each agent's last report."""
        now = now or time.time()
        out = []
        for device, kind, *_ in devices:
            if device.id in reports:
                out += self._from_agent(device, reports[device.id], now)
            elif device.updates is not None:
                out += self._from_connection(device, now)
            elif device.id.startswith("switch:"):
                out.append(self._from_switch(device, now))
            elif kind.type in CANT_SAY and not device.id.endswith((":internet", ":site", ":collector")):
                has = str(device.info.get("Firmware") or "")  # a printer says which one it has, but not whether there's a newer one
                out.append(self._line(device, "unknown", CANT_SAY[kind.type], "It can't say if there's a newer version" if has else "It can't say which version it has", has, [],
                                      how=["Open its own page or app and look for firmware or updates."]))
        for row in out:
            row["area"] = "software" if row["device"].startswith("homeassistant:") else "hardware"
            self._settle(row, now)
        return sorted(out, key=lambda r: (ORDER.index(r["why"]), r["skipped"], r["since"] or now, r["name"].casefold()))

    def _line(self, device, why: str, kind: str, title: str, now_has: str, names: list[str], since: float | None = None, new: str = "", how=(), source: str = "", note: str = "", count: int = 0, link: str = "") -> dict:
        """One line of the page."""
        same = hashlib.sha256("|".join([title if not names else "", new, *names]).encode()).hexdigest()[:12]
        return {"key": f"{device.id}|{same}", "device": device.id, "name": device.name, "kind": kind, "why": why, "title": title, "now": now_has, "new": new, "names": names[:MOST_NAMES],
                "since": since, "how": list(how), "source": source, "note": note, "link": link, "count": count or len(names), "behind": len(self.network.picture()[0].behind(device.id)) if device.category == "network" else 0}

    def _settle(self, row: dict, now: float) -> None:
        """What a person has said about it: skipped until something newer, or looked at by hand."""
        said = self.settings.values["patches"]
        row["skipped"] = row["key"] in said["skipped"]
        looked = said["looked"].get(row["device"])
        row["looked"] = looked
        if row["why"] == "unknown" and looked and now - looked < LOOK_AGAIN:
            row["why"] = "ok"

    def _from_agent(self, device, report: dict, now: float) -> list[dict]:
        """A machine with an agent on it."""
        waiting, system = report.get("updates"), cut(report.get("os"), 60)
        waiting = waiting if isinstance(waiting, dict) else {}
        kind = cut(waiting.get("by"))
        reboot = next((cut(i.get("detail")) for i in listed(report.get("issues")) if isinstance(i, dict) and i.get("name") == "Reboot"), "")
        out = []
        if report.get("restart_pending") or reboot:
            reasons = ", ".join(cut(r, 60) for r in listed(report.get("restart_reasons")) if r)
            out.append(self._line(device, "restart", system, "Installed, needs a restart", reasons or "Updates", ["restart"], self.waiting_since(f"{device.id}|restart", ["restart"], now),
                                  how=["Save any work on it, then restart it."], source="Its agent said so", count=1))
        else:
            self.waiting_since(f"{device.id}|restart", [], now)
        if kind not in SYSTEMS:
            if not out:
                older, by_itself = "updates" not in report, report.get("can_update") and self.settings.values["agent_updates"]
                title = "It can't say" if not older else "Its agent is an older one, and updates itself soon" if by_itself else "Its agent is too old to say"
                out.append(self._line(device, "unknown", system, title, "", [], how=["Look on the machine itself.", *(["To see it here, bring its agent up to date in *Settings*, *Agents*."] if older and not by_itself else [])]))
            return out
        word, how = SYSTEMS[kind]
        items = [i for i in listed(waiting.get("names")) if isinstance(i, dict)][:MOST_NAMES]
        names = [cut(f"{cut(i.get('name'))} {cut(i.get('new'))}") for i in items]
        count, security = (min(99_999, max(0, int(number(waiting.get(k)) or 0))) for k in ("count", "security"))
        looked = min(now, max(0.0, number(waiting.get("looked")) or 0))  # a clock can be wrong by years, and a date before 1970 can't be written
        since = self.waiting_since(device.id, [cut(i.get("name")) for i in items], now)
        if count:
            title = names[0] if count == 1 and names and kind == "macos" else f"{count} {word}{'' if count == 1 else 's'}"
            out.append(self._line(device, "security" if security else "update", system, title, f"{security} of them for security" if security and count > 1 else "For security" if security else "",
                                  names, since, how=how, source="Its agent asked the system", count=count, note="" if not security else "At least one of these closes a known security hole."))
        elif now - looked > OLD_NEWS and not out:          # nothing waiting means nothing if it hasn't looked
            clock = time.localtime(looked)
            when = f"since {clock.tm_mday} {time.strftime('%b', clock)}" if looked else "yet"  # "%-d" would do on Linux, but Windows doesn't know it
            out.append(self._line(device, "unknown", system, f"Hasn't looked for updates {when}", "", [], how=how, source="Its agent asked the system"))
        elif not out:
            out.append(self._line(device, "ok", system, "Up to date", "", [], source="Its agent asked the system"))
        return out

    def _from_connection(self, device, now: float) -> list[dict]:
        """Something that says for itself what's newer: UniFi, QNAP or Home Assistant."""
        source = device.source.split(":")[0]
        maker = {"unifi": "UniFi", "qnap": "QNAP", "homeassistant": "Home Assistant"}.get(source, "")
        how = {"unifi": ["In UniFi Network, open *UniFi Devices* and choose this one.", "Press *Update*."],
               "qnap": ["On the NAS, open *Control Panel*, *System*, then *Firmware Update*.", "Save a copy of its settings first, under *Backup/Restore*."],
               "homeassistant": ["In Home Assistant, open *Settings*, *System*, then *Updates*.", "Make a backup first, then press *Update*."]}.get(source, [])
        since = self.waiting_since(device.id, [cut(f"{u['name']} {u.get('new', '')}") for u in device.updates], now)
        model = device.info.get("Model", "")
        if not device.updates:
            return [self._line(device, "ok", f"{maker} {model}".strip(), "Up to date", device.info.get("Firmware", "") or device.info.get("Version", ""), [], source=f"{maker} said so")]
        out = []
        for update in device.updates[:MOST_NAMES]:
            new, has = cut(update.get("new"), 60), cut(update.get("now"), 60)
            title = f"{update['name']} {new}".strip() if new else "Newer firmware"
            out.append(self._line(device, "security" if update.get("security") else "update", update["name"] if source == "homeassistant" else f"{maker} {model}".strip(), title,
                                  f"You have {has}" if has else f"Ready in {maker}", [f"{update['name']} {new}"], since, new, how, f"{maker} said so"))
        return out

    def _from_switch(self, device, now: float) -> dict:
        """A switch: it says what it has, and the list in app/firmware.py says what's newest."""
        make, version = device.info.get("Make", ""), device.info.get("Firmware", "")
        known = newest_for(make, version)
        kind = " ".join(filter(None, (make, device.info.get("Model"))))
        if known and known["behind"]:
            return self._line(device, "security", kind, f"Firmware {known['new']}", f"You have {version}", [known["new"]], self.waiting_since(device.id, [known["new"]], now), known["new"],
                              [f"Download it from {make}, for exactly this model: {known['model']}.", "Save a copy of the switch's settings.", "On the switch, open *Maintenance*, *Firmware* and choose the file.",
                               "It restarts by itself when it's done."], "Asked the switch", known["why"], link=known["notice"])
        self.waiting_since(device.id, [], now)
        if known:
            return self._line(device, "ok", kind, "Up to date", version, [], source=f"Asked the switch. Newest known on {LISTED_ON}")
        return self._line(device, "unknown", kind, "Not on our list of newest versions", f"You have {version}" if version else "", [], source="Asked the switch",
                          how=[f"Look on {make or 'the maker'}'s support page for this exact model.", "Compare the version there with the one above."])

    # ------------------------------------------------------------------ the page
    def view(self, devices: list[tuple], reports: dict[str, dict], now: float | None = None) -> dict:
        """The whole page."""
        rows = self.rows(devices, reports, now)
        live = [r for r in rows if not r["skipped"]]
        return {"rows": rows, "counts": {why: sum(r["why"] == why for r in live) for why in ORDER}, "listed_on": LISTED_ON}
