"""
Issues: the small help desk, and the one place that decides when to alert.

What it does:
    Every problem on a device becomes an issue with a number. People can
    comment on it, take it, mute it or resolve it. The rules:

      * An issue opens once a problem has lasted 2 minutes, so a blip that
        fixes itself never bothers anyone. It closes by itself once the
        problem has been gone for 2 minutes.
      * One alert when it opens, one when it's back. In between there's only
        one more if it gets worse (a warning turns critical, or it goes down).
      * If it happens again within a week, the same issue opens again with its
        whole story, says it has returned, and alerts again.
      * Someone can resolve it by hand. If it's still broken an hour later it
        comes back the same way, so a real fault can't be hidden by accident.
      * If nobody takes it, comments or mutes it for a while, whoever is down
        as the backup is told once too.
      * A mute lasts 8 hours at most. If it's still broken when the mute ends,
        it goes back to being an open issue and alerts again.
      * During a maintenance window (app/maintenance.py) issues are written
        down but alerts wait until it ends.

    This file only decides *that* an alert is due. app/mailer.py sends them.

What uses it: app/main.py, which gives it the current problems every half
minute, and the Issues and Maintenance screens.
What it needs: the database from app/store.py, and app/maintenance.py.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass

from .maintenance import covers, on_until

CONFIRM_SECONDS = 120              # how long a problem, or a recovery, must last before it counts
COME_BACK_SECONDS = 3600           # resolved by hand but still broken: back after an hour
SAME_ISSUE_SECONDS = 7 * 86400     # happening again within a week opens the same issue again
MAX_MUTE_HOURS = 8
MISSING_SECONDS = 600              # a device gone from the list this long has been removed, not just restarted
MAX_COMMENT = 4000

# How bad each level is. Higher numbers alert again when an issue gets worse.
LEVELS = {"warn": 1, "crit": 2, "down": 3}
LEVEL_WORDS = {"warn": "Warning", "crit": "Critical", "down": "Down"}
BOX_BEACON = "Box Beacon"  # who the automatic lines in an issue's story are from
# Issues a person opened. No reading can say when they're over, so they stay open until a person resolves them.
STRANGER, REPORTED = "Unknown device", "Reported"
BY_HAND = (STRANGER, REPORTED)

FIELDS = ("id", "device_id", "device_name", "area", "check_name", "detail", "level", "status", "opened", "crit_since",
          "closed", "closed_by", "owner", "returned", "alerted", "why", "cleared", "told_at", "passed_on")


@dataclass
class Problem:
    """One thing wrong now: which device, which check, how bad, and what it says."""

    device_id: str
    device_name: str
    area: str
    check: str
    detail: str
    level: str  # "warn", "crit" or "down"


@dataclass
class Alert:
    """An alert that's due. `kind` is new, returned, worse, unmuted, nobody (nobody has responded) or back."""

    kind: str
    issue: dict


class Issues:
    """Every issue, its story, and the mutes."""

    def __init__(self, db: sqlite3.Connection, windows=lambda: []):
        """`db` is the main database; `windows()` gives the maintenance windows planned in Settings."""
        self.db = db
        self.windows = windows
        self.behind = lambda device_id: ""  # what a device is connected through. app/main.py points this at the map.
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS issues (
                id INTEGER PRIMARY KEY AUTOINCREMENT, device_id TEXT, device_name TEXT, area TEXT, check_name TEXT,
                detail TEXT, level TEXT, status TEXT, opened REAL, crit_since REAL, closed REAL, closed_by TEXT,
                owner TEXT, returned INTEGER, alerted INTEGER, why TEXT, cleared INTEGER, told_at REAL, passed_on INTEGER DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS issues_key ON issues(device_id, check_name);
            CREATE TABLE IF NOT EXISTS issue_story (
                issue INTEGER, ts REAL, who TEXT, kind TEXT, text TEXT
            );
            CREATE INDEX IF NOT EXISTS issue_story_issue ON issue_story(issue);
            CREATE TABLE IF NOT EXISTS mutes (
                id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, target TEXT, name TEXT, started REAL, until REAL,
                who TEXT, note TEXT
            );
            """
        )
        # When people were told, and whether the backup has been, are new since 2.3. An older table gets them here.
        columns = {column[1] for column in db.execute("PRAGMA table_info(issues)")}
        for name, kind in (("told_at", "REAL"), ("passed_on", "INTEGER DEFAULT 0")):
            if name not in columns:
                db.execute(f"ALTER TABLE issues ADD COLUMN {name} {kind}")
        # The open issues, by (device, check), kept in memory because they're looked at every half minute.
        self.open: dict[tuple[str, str], dict] = {
            (row["device_id"], row["check_name"]): row for row in self._read("status = 'open'")}
        self.bad_since: dict[tuple[str, str], float] = {}    # problems seen but not lasting long enough yet
        self.good_since: dict[tuple[str, str], float] = {}   # recoveries seen but not lasting long enough yet
        self.missing_since: dict[str, float] = {}            # devices with issues that aren't in the list now

    # ------------------------------------------------------------------ reading and writing
    def _read(self, where: str, values: tuple = (), more: str = "") -> list[dict]:
        """Issues matching a condition, as dictionaries. `where` is only ever text from this file."""
        rows = self.db.execute(f"SELECT {', '.join(FIELDS)} FROM issues WHERE {where} {more}", values)
        return [dict(zip(FIELDS, row)) for row in rows]

    def _change(self, issue: dict, **new) -> None:
        """Change some of an issue's fields, in memory and on disk."""
        issue.update(new)
        names = ", ".join(f"{name} = ?" for name in new)
        self.db.execute(f"UPDATE issues SET {names} WHERE id = ?", (*new.values(), issue["id"]))

    def _tell(self, issue_id: int, text: str, now: float, who: str = BOX_BEACON, kind: str = "note") -> None:
        """Add a line to an issue's story."""
        self.db.execute("INSERT INTO issue_story VALUES (?,?,?,?,?)", (issue_id, now, who, kind, text))

    def find(self, issue_id: int) -> dict:
        """One issue, or KeyError. Open ones are the very same dictionary as in self.open."""
        for issue in self.open.values():
            if issue["id"] == issue_id:
                return issue
        rows = self._read("id = ?", (issue_id,))
        if not rows:
            raise KeyError(issue_id)
        return rows[0]

    # ------------------------------------------------------------------ is it quiet?
    def on_the_way_out(self, device_id: str) -> list[str]:
        """The devices this one is connected through, nearest first: its switch, the switch that's on, and so on."""
        found = []
        while (device_id := self.behind(device_id)) and device_id not in found:
            found.append(device_id)
        return found

    def quiet(self, device_id: str, area: str, now: float, issue_id: int | None = None, level: str = "") -> dict | None:
        """Why alerts are being held back for this device or issue, or None if they aren't.

        Planned downtime on a switch also covers what's behind it, but only for not answering:
        a disk that fails on a server while its switch is being updated is still news.
        When several reasons apply, the one that lasts longest is given.
        """
        reasons = []
        for mute in self.mutes(now):
            if (mute["kind"] == "issue" and mute["target"] == str(issue_id)) or \
                    (mute["kind"] != "issue" and covers({"kind": mute["kind"], "id": mute["target"]}, device_id, area)):
                reasons.append({"how": "mute", "id": mute["id"], "until": mute["until"], "who": mute["who"], "note": mute["note"]})
        through = set(self.on_the_way_out(device_id)) if level == "down" else set()
        for window in self.windows():
            if any(covers(target, device_id, area) or (target["kind"] == "device" and target["id"] in through) for target in window["targets"]):
                until = on_until(window, now)
                if until:
                    reasons.append({"how": "maintenance", "id": window["id"], "until": until, "who": "", "note": window["name"]})
        return max(reasons, key=lambda reason: reason["until"]) if reasons else None

    # ------------------------------------------------------------------ the half-minute look
    def sync(self, problems: list[Problem], unsure: set, known: set[str], now: float | None = None) -> list[Alert]:
        """Compare what's wrong now with the open issues. Returns the alerts that are due.

        `unsure` holds what Box Beacon can't judge now: whole devices that are
        offline or whose connection is failing, or single (device, check) pairs
        with no reading. Their issues are left exactly as they are, so losing
        touch with something never looks like it being fixed.
        `known` holds every device in the list.
        """
        now = now or time.time()
        self._end_mutes(now)
        alerts: list[Alert] = []
        current = {(p.device_id, p.check): p for p in problems}
        cannot_say = lambda key: key[1] in BY_HAND or key in unsure or key[0] in unsure  # noqa: E731

        # Problems that stopped before they counted, and ones someone resolved by hand that are now really fixed.
        for key in [k for k in self.bad_since if k not in current and not cannot_say(k)]:
            del self.bad_since[key]
        for issue in self._read("status = 'resolved' AND cleared = 0"):
            key = (issue["device_id"], issue["check_name"])
            if key not in current and not cannot_say(key):
                self._change(issue, cleared=1)

        for key, problem in current.items():
            self.good_since.pop(key, None)
            issue = self.open.get(key)
            if issue:
                self._still_wrong(issue, problem, now)
            elif now - self.bad_since.setdefault(key, now) >= CONFIRM_SECONDS:
                self._open_issue(key, problem, now)

        for key, issue in list(self.open.items()):
            if key[0] in known:
                self.missing_since.pop(key[0], None)
            if key in current or cannot_say(key):
                self.good_since.pop(key, None)
            elif key[0] not in known:
                if now - self.missing_since.setdefault(key[0], now) >= MISSING_SECONDS:
                    self._close(issue, now, "This device isn't being watched any more")
            elif now - self.good_since.setdefault(key, now) >= CONFIRM_SECONDS:
                alerts += self._recovered(issue, self.good_since.pop(key))

        for issue in self.open.values():
            if LEVELS[issue["level"]] > issue["alerted"] and not self.quiet(issue["device_id"], issue["area"], now, issue["id"], issue["level"]):
                alerts.append(Alert(issue["why"] if issue["alerted"] == 0 else "worse", dict(issue)))
                self._change(issue, alerted=LEVELS[issue["level"]], told_at=now, passed_on=0)
        self.db.commit()
        return alerts

    def unanswered(self, after: float, now: float | None = None) -> list[Alert]:
        """Critical issues that people were told about this many seconds ago and nobody has touched. Each is only given once.

        Taking it, commenting on it, muting it or resolving it all count as responding.
        """
        now, due = now or time.time(), []
        for issue in self.open.values():
            told_at = issue["told_at"]
            if issue["passed_on"] or not told_at or now - told_at < after or issue["alerted"] < LEVELS["crit"] or issue["level"] == "warn" or issue["owner"]:
                continue
            touched = self.db.execute("SELECT 1 FROM issue_story WHERE issue = ? AND ts >= ? AND who != ? LIMIT 1", (issue["id"], told_at, BOX_BEACON)).fetchone()
            if touched or self.quiet(issue["device_id"], issue["area"], now, issue["id"], issue["level"]):
                continue
            self._change(issue, passed_on=1)
            self._tell(issue["id"], f"Nobody has responded in {spell(now - told_at)}, so the backup has been told too", now)
            due.append(Alert("nobody", dict(issue)))
        if due:
            self.db.commit()
        return due

    def _still_wrong(self, issue: dict, problem: Problem, now: float) -> None:
        """An open issue's problem is still there: keep its details up to date."""
        new = {name: value for name, value in (("detail", problem.detail), ("device_name", problem.device_name),
                                               ("area", problem.area), ("level", problem.level)) if issue[name] != value}
        if "level" in new:
            if LEVELS[problem.level] > LEVELS[issue["level"]]:
                self._tell(issue["id"], f"Got worse: {LEVEL_WORDS[problem.level].lower()}. {problem.detail}", now)
            new["crit_since"] = (issue["crit_since"] or now) if problem.level != "warn" else None
        if new:
            self._change(issue, **new)

    def _open_issue(self, key: tuple[str, str], problem: Problem, now: float) -> None:
        """A problem has lasted long enough: open an issue, or open the last one again if it's recent."""
        since = self.bad_since.get(key, now)
        crit_since = since if problem.level != "warn" else None
        before = self._read("device_id = ? AND check_name = ?", key, "ORDER BY id DESC LIMIT 1")
        if before and now - before[0]["closed"] < SAME_ISSUE_SECONDS:
            issue = before[0]
            if not issue["cleared"] and now - issue["closed"] < COME_BACK_SECONDS:
                return  # someone resolved it but it's still broken: give them the hour
            told = "Still wrong an hour after it was resolved, so it's back" if not issue["cleared"] else "It has happened again"
            self._change(issue, status="open", opened=since, crit_since=crit_since, closed=None, closed_by="", level=problem.level,
                         detail=problem.detail, device_name=problem.device_name, area=problem.area,
                         returned=issue["returned"] + 1, alerted=0, why="returned", cleared=1)
            self._tell(issue["id"], f"Returned. {told}: {problem.detail}", now)
        else:
            cursor = self.db.execute(
                "INSERT INTO issues (device_id, device_name, area, check_name, detail, level, status, opened, crit_since, "
                "closed_by, owner, returned, alerted, why, cleared, passed_on) VALUES (?,?,?,?,?,?,'open',?,?,'','',0,0,'new',1,0)",
                (*key[:1], problem.device_name, problem.area, key[1], problem.detail, problem.level, since, crit_since))
            issue = self._read("id = ?", (cursor.lastrowid,))[0]
            self._tell(issue["id"], f"Box Beacon opened this issue: {problem.detail}", now)
        self.open[key] = issue
        self.bad_since.pop(key, None)

    def _recovered(self, issue: dict, back_since: float) -> list[Alert]:
        """The problem has gone: close the issue, and say so if people were told about the failure.

        Even while it's muted: anyone who was told something broke should hear that it's back.
        It's counted as bad as it was when they were told. A switch that has been down says
        "getting ready" for a minute first, which is only a warning, and someone who asked to
        hear only when things go down would never hear that it came back.
        """
        told = next((level for level, number in LEVELS.items() if number == issue["alerted"]), issue["level"])
        tell = [Alert("back", dict(issue, closed=back_since, level=told))] if issue["alerted"] else []
        self._close(issue, back_since, f"Back to normal after {spell(back_since - issue['opened'])}")
        return tell

    def _close(self, issue: dict, when: float, text: str, who: str = BOX_BEACON, cleared: int = 1) -> None:
        """Close an issue, and forget any mute that was only for it."""
        self._change(issue, status="resolved", closed=when, closed_by=who, cleared=cleared)
        self._tell(issue["id"], text, when, who, "note" if who == BOX_BEACON else "resolved")
        self.db.execute("DELETE FROM mutes WHERE kind = 'issue' AND target = ?", (str(issue["id"]),))
        self.open.pop((issue["device_id"], issue["check_name"]), None)
        for waiting in (self.good_since, self.bad_since):
            waiting.pop((issue["device_id"], issue["check_name"]), None)

    # ------------------------------------------------------------------ what people do
    def comment(self, issue_id: int, who: str, text: str, now: float | None = None) -> None:
        """Add someone's comment."""
        text = str(text or "").strip()
        if not text:
            raise ValueError("Type a comment first.")
        if len(text) > MAX_COMMENT:
            raise ValueError(f"That's a long one: keep a comment under {MAX_COMMENT} characters.")
        self._tell(self.find(issue_id)["id"], text, now or time.time(), who, "comment")
        self.db.commit()

    def give_to(self, issue_id: int, owner: str, who: str, now: float | None = None) -> None:
        """Say who is looking after an issue, or "" for nobody."""
        issue, owner = self.find(issue_id), str(owner or "").strip()[:60]
        if owner == issue["owner"]:
            return
        self._change(issue, owner=owner)
        self._tell(issue_id, f"{who} took this issue" if owner == who else f"{who} gave this issue to {owner}" if owner
                   else f"{who} let go of this issue", now or time.time())
        self.db.commit()

    def resolve(self, issue_id: int, who: str, now: float | None = None) -> None:
        """Someone says it's dealt with. If it's still wrong in an hour, it comes back."""
        issue = self.find(issue_id)
        if issue["status"] != "open":
            raise ValueError("That issue is already resolved.")
        self._close(issue, now or time.time(), "Resolved", who, cleared=int(issue["check_name"] in BY_HAND))
        self.db.commit()

    def raise_by_hand(self, device_id: str, name: str, area: str, check: str, detail: str, who: str, now: float | None = None) -> int:
        """Someone has something to report. It's an issue at once, and people are told at the next look. Returns its number.

        If the same thing has already been reported, theirs is added to that as a comment.
        """
        now, key = now or time.time(), (device_id, check)
        if key in self.open:
            self._tell(self.open[key]["id"], detail, now, who, "comment")
            self.db.commit()
            return self.open[key]["id"]
        cursor = self.db.execute(
            "INSERT INTO issues (device_id, device_name, area, check_name, detail, level, status, opened, closed_by, owner, returned, alerted, why, cleared, passed_on) "
            "VALUES (?,?,?,?,?,'warn','open',?,'','',0,0,'new',1,0)", (device_id, name, area, check, detail, now))
        self.open[key] = self._read("id = ?", (cursor.lastrowid,))[0]
        self._tell(cursor.lastrowid, detail, now, who, "comment")
        self.db.commit()
        return cursor.lastrowid

    def reopen(self, issue_id: int, who: str, now: float | None = None) -> None:
        """Open a resolved issue again by hand."""
        issue, now = self.find(issue_id), now or time.time()
        key = (issue["device_id"], issue["check_name"])
        if issue["status"] == "open":
            raise ValueError("That issue is already open.")
        if key in self.open:
            raise ValueError(f"Issue {self.open[key]['id']} is already open for the same problem. Use that one.")
        # Already alerted: opening it by hand shouldn't email everyone.
        self._change(issue, status="open", closed=None, closed_by="", alerted=LEVELS[issue["level"]], cleared=1)
        self._tell(issue_id, f"{who} opened this issue again", now)
        self.open[key] = issue
        self.db.commit()

    def forget_device(self, device_id: str, now: float | None = None) -> None:
        """A device was removed by hand: close its issues without alerting."""
        for issue in [i for i in self.open.values() if i["device_id"] == device_id]:
            self._close(issue, now or time.time(), "This device isn't being watched any more")
        self.db.commit()

    # ------------------------------------------------------------------ mutes
    def mutes(self, now: float | None = None) -> list[dict]:
        """The mutes on now, the first to end first."""
        names = ("id", "kind", "target", "name", "started", "until", "who", "note")
        rows = self.db.execute(f"SELECT {', '.join(names)} FROM mutes WHERE until > ? ORDER BY until", (now or time.time(),))
        return [dict(zip(names, row)) for row in rows]

    def mute(self, kind: str, target: str, name: str, hours: float, who: str, note: str = "", now: float | None = None) -> None:
        """Hold back alerts for one issue, a device, an area or everything, for up to 8 hours."""
        now = now or time.time()
        if kind not in ("issue", "device", "area", "all"):
            raise ValueError("Choose what to mute: an issue, a device, an area or everything.")
        try:
            hours = float(hours)
        except (TypeError, ValueError):
            hours = 0
        if not 0 < hours <= MAX_MUTE_HOURS:  # also refuses "not a number", which fails every comparison
            raise ValueError(f"A mute lasts from a few minutes to {MAX_MUTE_HOURS} hours. For longer, plan maintenance.")
        if kind == "issue" and self.find(int(target))["status"] != "open":
            raise ValueError("That issue is resolved, so there's nothing to mute.")
        self.db.execute("DELETE FROM mutes WHERE kind = ? AND target = ?", (kind, target))  # a new mute replaces the old
        self.db.execute("INSERT INTO mutes (kind, target, name, started, until, who, note) VALUES (?,?,?,?,?,?,?)",
                        (kind, target, name[:80], now, now + hours * 3600, who, str(note or "").strip()[:200]))
        until = time.strftime("%H:%M", time.localtime(now + hours * 3600))
        for issue in self._covered(kind, target):
            self._tell(issue["id"], f"{who} muted {'this issue' if kind == 'issue' else name} until {until}"
                       + (f": {str(note).strip()[:200]}" if note else ""), now)
        self.db.commit()

    def unmute(self, mute_id: int, who: str, now: float | None = None) -> None:
        """End a mute early. No new alert: the person doing it is already looking at it."""
        mute = next((m for m in self.mutes(now) if m["id"] == mute_id), None)
        if not mute:
            raise KeyError(mute_id)
        self.db.execute("DELETE FROM mutes WHERE id = ?", (mute_id,))
        for issue in self._covered(mute["kind"], mute["target"]):
            self._tell(issue["id"], f"{who} ended the mute", now or time.time())
        self.db.commit()

    def _covered(self, kind: str, target: str) -> list[dict]:
        """The open issues a mute covers."""
        if kind == "issue":
            return [i for i in self.open.values() if str(i["id"]) == target]
        return [i for i in self.open.values() if covers({"kind": kind, "id": target}, i["device_id"], i["area"])]

    def _end_mutes(self, now: float) -> None:
        """Mutes that have run out: anything still wrong goes back to being an alert."""
        ended = self.db.execute("SELECT id, kind, target, until FROM mutes WHERE until <= ?", (now,)).fetchall()
        for mute_id, kind, target, until in ended:
            self.db.execute("DELETE FROM mutes WHERE id = ?", (mute_id,))
            for issue in self._covered(kind, target):
                self._tell(issue["id"], "The mute ended and this is still wrong, so it's an alert again", until)
                self._change(issue, alerted=0, why="unmuted")

    # ------------------------------------------------------------------ what the screens show
    def listing(self, now: float | None = None, resolved_days: int = 30) -> list[dict]:
        """Every open issue, and those resolved in the last 30 days, newest first, with how many comments each has."""
        now = now or time.time()
        comments = dict(self.db.execute("SELECT issue, COUNT(*) FROM issue_story WHERE kind = 'comment' GROUP BY issue"))
        rows = list(self.open.values()) + self._read("status = 'resolved' AND closed > ?", (now - resolved_days * 86400,),
                                                     "ORDER BY closed DESC LIMIT 500")
        return [{**self._public(row), "comments": comments.get(row["id"], 0),
                 "quiet": self.quiet(row["device_id"], row["area"], now, row["id"], row["level"]) if row["status"] == "open" else None}
                for row in sorted(rows, key=lambda row: -row["opened"])]

    @staticmethod
    def _public(issue: dict) -> dict:
        """The fields the screens need."""
        return {name: issue[name] for name in ("id", "device_id", "device_name", "area", "check_name", "detail", "level",
                                               "status", "opened", "crit_since", "closed", "closed_by", "owner", "returned")}

    def at_the_time(self, device_id: str, start: float, end: float) -> int | None:
        """The number of the issue there was about a device between two times, or None. Short problems never become one."""
        row = self.db.execute("SELECT id FROM issues WHERE device_id = ? AND opened <= ? AND (closed IS NULL OR closed >= ?) ORDER BY id DESC LIMIT 1", (device_id, end, start)).fetchone()
        return row[0] if row else None

    def one(self, issue_id: int, now: float | None = None) -> dict:
        """One issue with its whole story, and when the same thing was seen before."""
        issue, now = self.find(issue_id), now or time.time()
        story = self.db.execute("SELECT ts, who, kind, text FROM issue_story WHERE issue = ? ORDER BY ts, rowid", (issue_id,))
        earlier = self._read("device_id = ? AND check_name = ? AND id < ?", (issue["device_id"], issue["check_name"], issue_id),
                             "ORDER BY id DESC LIMIT 5")
        return {**self._public(issue), "story": [dict(zip(("ts", "who", "kind", "text"), row)) for row in story],
                "earlier": [{"id": old["id"], "opened": old["opened"], "closed": old["closed"]} for old in earlier],
                "quiet": self.quiet(issue["device_id"], issue["area"], now, issue_id, issue["level"]) if issue["status"] == "open" else None}

    def counts(self, now: float | None = None) -> dict:
        """How many issues are open and how many of those are being kept quiet, for the menu."""
        now = now or time.time()
        held = sum(bool(self.quiet(i["device_id"], i["area"], now, i["id"], i["level"])) for i in self.open.values())
        return {"open": len(self.open) - held, "muted": held}

    def for_device(self, device_id: str) -> dict:
        """The open issues on one device: check name -> issue number."""
        return {check: issue["id"] for (device, check), issue in self.open.items() if device == device_id}

    def opened_by_hand(self) -> dict:
        """The open issues that a person reported: device id -> issue number."""
        return {device: issue["id"] for (device, check), issue in self.open.items() if check in BY_HAND}

    def prune(self, keep_days: int, now: float | None = None) -> None:
        """Delete issues resolved longer ago than Settings says to keep them, with their comments."""
        cutoff = (now or time.time()) - keep_days * 86400
        self.db.execute("DELETE FROM issue_story WHERE issue IN (SELECT id FROM issues WHERE status = 'resolved' AND closed < ?)",
                        (cutoff,))
        self.db.execute("DELETE FROM issues WHERE status = 'resolved' AND closed < ?", (cutoff,))
        self.db.commit()


def spell(seconds: float) -> str:
    """A length of time in words, e.g. "24 minutes" or "3 h 12 m"."""
    minutes = max(0, int(seconds // 60))
    if minutes < 60:
        return f"{minutes} minute{'' if minutes == 1 else 's'}"
    hours, minutes = divmod(minutes, 60)
    if hours < 48:
        return f"{hours} h {minutes:02d} m"
    return f"{hours // 24} days"
