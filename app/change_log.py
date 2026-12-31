"""
Who changed what: a line for every change someone makes in Box Beacon.

What it does:
    Writes down each change with who made it, when, and how they were signed
    in. It happens in one place, as each request goes by, so no page can forget
    to. Signing in is noted too, and so are wrong passwords, at most once every
    ten minutes for each name.

    What was typed isn't kept, because it could be a password. Only the name of
    what was changed is, which app/main.py looks up or finds in the request.

    Every address that changes something must be in WORDS or in QUIET. A test
    checks that, so a new one can't be missed.

What uses it: app/main.py, for every request, and Settings, Change log.
What it needs: the database from app/store.py.
"""

from __future__ import annotations

import sqlite3
import time

WRONG_AGAIN = 600  # seconds before another wrong password for the same name gets a line of its own

WORDS = {
    ("PUT", "/api/settings"): "Changed whether new versions install themselves",
    ("POST", "/api/updates/install"): "Asked for the new version to be installed",
    ("PUT", "/api/settings/qnap"): "Changed the QNAP login or addresses",
    ("DELETE", "/api/settings/qnap"): "Cleared the QNAP login and addresses",
    ("PUT", "/api/settings/connection/{kind}"): "Changed a connection",
    ("DELETE", "/api/settings/connection/{kind}"): "Removed a connection",
    ("POST", "/api/settings/connection/{kind}/adopt"): "Copied a connection from config.yaml",
    ("PUT", "/api/settings/alerts"): "Changed when people are told",
    ("POST", "/api/settings/alerts/channels"): "Added somewhere to send alerts",
    ("PUT", "/api/settings/alerts/channels/{ident}"): "Changed somewhere alerts are sent",
    ("DELETE", "/api/settings/alerts/channels/{ident}"): "Stopped sending alerts somewhere",
    ("PUT", "/api/settings/email"): "Changed the email alerts",
    ("PUT", "/api/settings/history"): "Changed how much history is kept",
    ("PUT", "/api/settings/cloud"): "Changed a cloud connection",
    ("DELETE", "/api/settings/cloud/{connection_id}"): "Removed a cloud connection",
    ("PUT", "/api/cloud/budget/{connection_id}"): "Changed a cloud budget",
    ("POST", "/api/settings/keys"): "Made a key for another program",
    ("DELETE", "/api/settings/keys/{ident}"): "Removed a key for another program",
    ("POST", "/api/settings/assistants"): "Connected an AI assistant with a key",
    ("POST", "/assistant/allow"): "Let an AI assistant sign in",
    ("POST", "/api/settings/assistants/{ident}/connect"): "Connected an AI assistant again",
    ("POST", "/api/settings/assistants/{ident}/stop"): "Stopped an AI assistant from looking",
    ("DELETE", "/api/settings/assistants/{ident}"): "Removed an AI assistant",
    ("PUT", "/api/internet"): "Changed the internet record's settings",
    ("PUT", "/api/device-types/devices/{dev_id:path}"): "Changed a device's type, name in its bubble or model",
    ("POST", "/api/device-types/rules"): "Added a rule for device types",
    ("DELETE", "/api/device-types/rules/{index}"): "Removed a rule for device types",
    ("PUT", "/api/notes/{device_id:path}"): "Wrote down where a device is, or what to know about it",
    ("DELETE", "/api/devices/{dev_id:path}"): "Removed a device",
    ("POST", "/api/checks"): "Started watching something",
    ("POST", "/api/checks/many"): "Started watching several things",
    ("POST", "/api/checks/stop"): "Stopped watching several things",
    ("POST", "/api/checks/linux"): "Made an install line for a Pi or Linux machine",
    ("PUT", "/api/scan"): "Changed which networks are scanned",
    ("POST", "/api/scan/ignore"): "Ignored something on the network, or brought it back",
    ("POST", "/api/arrivals"): "Said whose something new is",
    ("POST", "/api/certificates"): "Added a website",
    ("PUT", "/api/certificates"): "Changed when certificates warn",
    ("DELETE", "/api/certificates/{site_id}"): "Removed a website",
    ("PUT", "/api/joins/{thing_id:path}"): "Moved something on the Map",
    ("POST", "/api/joins/fine"): "Said there's no hidden switch on a port",
    ("POST", "/api/switches"): "Added a switch",
    ("PUT", "/api/switches/{switch_id}"): "Changed a switch",
    ("DELETE", "/api/switches/{switch_id}"): "Removed a switch",
    ("POST", "/api/switches/{switch_id}/ports"): "Added something to a switch",
    ("PUT", "/api/switches/{switch_id}/ports"): "Said which port something is in",
    ("DELETE", "/api/switches/{switch_id}/ports/{name_id}"): "Took a name off a port",
    ("PUT", "/api/switch-finder/names"): "Changed the read-only name for switches",
    ("POST", "/api/switch-finder/ignore"): "Ignored a switch that was found, or brought it back",
    ("PUT", "/api/building/places"): "Said where something is in the building",
    ("PUT", "/api/building/names"): "Changed what something is called",
    ("PUT", "/api/building/floors"): "Changed the plan of the building",
    ("DELETE", "/api/building/floors"): "Went back to the plan made from names",
    ("POST", "/api/building/rooms"): "Added a room to the plan of the building",
    ("PUT", "/api/makes"): "Switched reading smart things on or off",
    ("POST", "/api/makes/meross"): "Fetched the names of Meross things",
    ("POST", "/api/makes/tplink"): "Signed in to read Tapo and Kasa things",
    ("POST", "/api/makes/hue"): "Connected a Hue Bridge",
    ("DELETE", "/api/makes/{key}"): "Forgot what was kept to read a make of smart thing",
    ("PUT", "/api/maintenance"): "Planned or changed downtime",
    ("DELETE", "/api/maintenance/{window_id}"): "Removed planned downtime",
    ("POST", "/api/mutes"): "Muted alerts",
    ("DELETE", "/api/mutes/{mute_id}"): "Ended a mute",
    ("POST", "/api/patches/skip"): "Skipped an update, or brought it back",
    ("POST", "/api/patches/looked"): "Said they had looked for updates",
    ("PUT", "/api/updates-plan"): "Changed when machines are updated",
    ("PUT", "/api/updates-plan/machines/{device:path}"): "Changed a machine's place in the update plan",
    ("POST", "/api/updates-plan/machines/{device:path}/allow"): "Made a line that lets Box Beacon update a machine",
    ("DELETE", "/api/updates-plan/machines/{device:path}/allow"): "Stopped Box Beacon updating a machine",
    ("POST", "/api/updates-plan/pause"): "Paused all updates, or carried on",
    ("POST", "/api/updates-plan/hold"): "Held an update back, or let it go",
    ("POST", "/api/updates-plan/early"): "Sent an update early, or put it back in the plan",
    ("POST", "/api/updates-plan/clear"): "Cleared the block on updates",
    ("POST", "/api/updates-plan/accept"): "Accepted the risk, so updates carry on without a machine",
    ("PUT", "/api/too-old/{key:path}"): "Said whether something is still looked after by its maker",
    ("PUT", "/api/away"): "Changed who to call when something breaks",
    ("PUT", "/api/handover"): "Changed the notes in the handover pack",
    ("PUT", "/api/wall"): "Switched the wall screen on or off",
    ("PUT", "/api/wall/name"): "Changed the wall screen's name",
    ("PUT", "/api/wall/building"): "Changed whether the wall screen shows the building",
    ("PUT", "/api/wall/frames"): "Changed which pages can show the wall screen",
    ("POST", "/api/wall/new-address"): "Gave the wall screen a new address",
    ("PUT", "/api/signin/https"): "Changed the local HTTPS address",
    ("DELETE", "/api/signin/own-certificate"): "Went back to Box Beacon's own certificate",
    ("PUT", "/api/signin/entra"): "Changed signing in with Microsoft",
    ("DELETE", "/api/signin/entra"): "Cleared signing in with Microsoft",
    ("POST", "/api/users"): "Added a person",
    ("PUT", "/api/users/{person_id}"): "Changed a person",
    ("DELETE", "/api/users/{person_id}"): "Removed a person",
    ("DELETE", "/api/users/{person_id}/two-step"): "Turned off someone's two-step sign-in",
    ("PUT", "/api/users/new"): "Changed what happens to people who aren't on the list",
    ("PUT", "/api/me/password"): "Changed their own password",
    ("POST", "/api/me/two-step/confirm"): "Turned on two-step sign-in",
    ("POST", "/api/me/two-step/off"): "Turned off their two-step sign-in",
    ("POST", "/api/agents/setup"): "Set up secure agents",
    ("POST", "/api/agents/restore"): "Restored the agent key from its recovery code",
    ("PUT", "/api/agents/address"): "Changed the address agents use",
    ("PUT", "/api/agents/updates"): "Changed whether agents update themselves",
    ("POST", "/api/agents/pcs"): "Added a computer",
    ("PUT", "/api/agents/pcs/{pc_id}"): "Renamed a computer",
    ("DELETE", "/api/agents/pcs/{pc_id}"): "Removed a computer and cancelled its certificate",
    ("POST", "/api/agents/pcs/{pc_id}/code"): "Made a new install code for a computer",
    ("DELETE", "/api/agents"): "Started agents over: every computer was removed",
}
# These look, test or report. They change nothing worth a line, or have a story of their own, like issues.
QUIET = {("POST", path) for path in (
    "/api/updates/check", "/api/settings/alerts/channels/{ident}/test", "/api/settings/email/test", "/api/reports/week/send", "/api/cloud/check", "/api/certificates/check", "/api/scan/start",
    "/api/internet/test", "/api/switch-finder/look", "/api/switch-finder/try", "/api/agents/check-code", "/api/agents/updates/again", "/api/issues/{issue_id}/{what}", "/api/reported", "/api/me/two-step/start", "/api/building/shape", "/api/makes/look",
    "/mcp", "/mcp/register", "/mcp/token")}  # the last three are AI assistants, not people. Settings, AI assistants has a list of what they asked


class ChangeLog:
    """Every change, newest last."""

    FIELDS = ("id", "ts", "who", "how", "what", "about")

    def __init__(self, db: sqlite3.Connection):
        """Make the table the first time."""
        self.db = db
        db.execute("CREATE TABLE IF NOT EXISTS changes (id INTEGER PRIMARY KEY, ts REAL, who TEXT, how TEXT, what TEXT, about TEXT)")
        db.commit()
        self.wrong: dict[str, float] = {}

    def note(self, who: str, what: str, about: str = "", how: str = "", now: float | None = None) -> None:
        """One line. A log that can't be written mustn't stop the change it's about."""
        try:
            self.db.execute("INSERT INTO changes (ts, who, how, what, about) VALUES (?,?,?,?,?)", (now or time.time(), who[:80], how[:40], what, " ".join(about.split())[:120]))
            self.db.commit()
        except sqlite3.Error as problem:
            print(f"[change log] couldn't write: {problem}")

    def request(self, method: str, path: str, person: dict, about: str = "") -> None:
        """Someone's change went through. `path` is the address as it's written in the code, with {id} and not the id itself."""
        if what := WORDS.get((method, path)):
            self.note(person["name"], what, about, person.get("via", ""))

    def wrong_password(self, name: str, address: str, now: float | None = None, what: str = "Got a password wrong") -> None:
        """Someone got a password wrong, or a code, which means they already had the password."""
        now, key = now or time.time(), f"{what}|{name.casefold()}|{address}"
        if now - self.wrong.get(key, 0) >= WRONG_AGAIN:
            self.wrong = {k: at for k, at in self.wrong.items() if now - at < WRONG_AGAIN}
            if len(self.wrong) < 500:  # a program trying thousands of names doesn't get to fill the disk
                self.wrong[key] = now
                self.note(f"Someone at {address or 'an unknown address'}", what, name[:60], "", now)

    def listing(self, search: str = "", before: int = 0, limit: int = 200) -> list[dict]:
        """Newest first. `search` looks in every column, and `before` is the number of the last line already shown."""
        like = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        rows = self.db.execute(f"SELECT {', '.join(self.FIELDS)} FROM changes WHERE (? = 0 OR id < ?) AND (who || ' ' || what || ' ' || about || ' ' || how) LIKE ? ESCAPE '\\' ORDER BY id DESC LIMIT ?",
                               (before, before, like, limit))
        return [dict(zip(self.FIELDS, row)) for row in rows]

    def prune(self, keep_days: int, now: float | None = None) -> None:
        """Forget what's older than events are kept."""
        self.db.execute("DELETE FROM changes WHERE ts < ?", ((now or time.time()) - keep_days * 86400,))
        self.db.commit()
