"""
Who's that? Notices when something new joins the network, and says so.

What it does:
    Remembers everything ever seen on the network by its hardware address.
    The first day is for learning what belongs there. After that, anything
    not seen before is news: Box Beacon says what it looks like and where
    it's connected, and asks whether it's yours.

      * "It's ours" is the end of it.
      * "Don't know it" opens an issue, so somebody looks into it.
      * A phone that changes its made-up address but keeps its name is the
        same phone, so that isn't news.
      * Lots at once is told once, not one at a time: it usually means Box
        Beacon has started looking somewhere it didn't before.

    It only looks and tells. It can't block anything.

What uses it: app/main.py, every half minute, and the New devices screen.
What it needs: the database from app/store.py, and app/scan.py to tell
made-up addresses from real ones.
"""

from __future__ import annotations

import sqlite3
import time

from .mailer import Story
from .scan import made_up, tidy_mac

LEARN_SECONDS = 24 * 3600    # how long to learn what's normal before anything counts as new
ASK_FOR_SECONDS = 14 * 86400  # after this long without an answer, it's plainly part of the place
WAIT_FOR_NAME = 90           # how long to wait for the name of something new before telling people
MANY = 5                     # more than this at once is told as one line
MOST_KEPT = 20_000


class Arrivals:
    """Everything that has ever been on the network, and what people said about it."""

    FIELDS = ("key", "mac", "name", "first_seen", "verdict", "by")

    def __init__(self, db: sqlite3.Connection):
        """`verdict` is "learnt", "fresh" (nobody has been told yet), "new" (waiting for an answer), "ours" or "unknown"."""
        self.db = db
        db.execute("CREATE TABLE IF NOT EXISTS arrivals (key TEXT PRIMARY KEY, mac TEXT, name TEXT, first_seen REAL, verdict TEXT, by TEXT) WITHOUT ROWID")
        db.commit()
        rows = db.execute(f"SELECT {', '.join(self.FIELDS)} FROM arrivals").fetchall()
        self.keys: dict[str, str] = {row[0]: row[4] for row in rows}
        self.names: dict[str, str] = {row[0]: row[2] for row in rows}
        # Seen, but nobody has been told yet: key -> (when, what's known about it).
        self.fresh: dict[str, tuple[float, dict]] = {row[0]: (row[3], {"key": row[0], "mac": row[1], "name": row[2] or row[1], "named": bool(row[2]), "address": "", "where": ""})
                                                     for row in rows if row[4] == "fresh"}
        self.since: float | None = min((row[3] for row in rows), default=None)

    def learning_until(self, now: float | None = None) -> float | None:
        """When it will know what's normal here, or None once it does. 0 if it hasn't seen anything yet."""
        if self.since is None:
            return 0
        until = self.since + LEARN_SECONDS
        return until if (now or time.time()) < until else None

    def start(self, now: float) -> None:
        """Start the first day, now that there's a way to see what's on the network. The line it writes says when, after a restart."""
        if self.since is None:
            self.since = now
            self._write("start", "", "", now, "learnt")
            self.db.commit()

    def _write(self, key: str, mac: str, name: str, seen: float, verdict: str) -> None:
        """Remember something, or change what's remembered about it."""
        self.keys[key], self.names[key] = verdict, name
        self.db.execute("INSERT INTO arrivals VALUES (?,?,?,?,?,'') ON CONFLICT(key) DO UPDATE SET name = excluded.name, verdict = excluded.verdict", (key, mac, name, seen, verdict))

    def look(self, here: list[dict], now: float | None = None) -> list[dict]:
        """Take note of what's on the network now, [{"mac", "address", "name", "named"...}]. Returns what's new, once.

        A switch notices something before anyone knows its name, so news without a name waits a moment for one.
        """
        now, changed = now or time.time(), False
        for item in here:
            key, name = key_of(item), item["name"] if item.get("named") else ""
            if not key or (key not in self.keys and len(self.keys) >= MOST_KEPT):
                continue
            if key not in self.keys:
                self.start(now)
                learning = now - self.since < LEARN_SECONDS
                self._write(key, item["mac"], name, now, "learnt" if learning else "fresh")
                changed = True
                if not learning:
                    self.fresh[key] = (now, {**item, "key": key})
            elif name and name != self.names[key]:
                self._write(key, item["mac"], name, now, self.keys[key])
                changed = True
            if key in self.fresh:
                self.fresh[key] = (self.fresh[key][0], {**item, "key": key})
        news = []
        for key, (seen, item) in list(self.fresh.items()):
            if not item["named"] and now - seen < WAIT_FOR_NAME:
                continue
            same = self._seen_before(item)
            self._write(key, item["mac"], self.names[key], seen, "learnt" if same else "new")
            changed = True
            del self.fresh[key]
            if not same:
                news.append({**item, "joined": seen})
        if changed:
            self.db.commit()
        return news

    def _seen_before(self, item: dict) -> bool:
        """The same name under another made-up address, or with no hardware address to go by, is something that was here before."""
        if not item["named"] or (item["mac"] and not made_up(item["mac"])):
            return False
        name = item["name"].casefold()
        return any(known.casefold() == name and key != item["key"] and self.keys[key] != "fresh" and (key.startswith("at:") or made_up(key)) for key, known in self.names.items() if known)

    def answer(self, key: str, ours: bool, who: str) -> None:
        """Someone has said whether it's theirs."""
        if self.keys.get(key) not in ("new", "unknown", "ours"):
            raise KeyError(key)
        self.keys[key] = "ours" if ours else "unknown"
        self.db.execute("UPDATE arrivals SET verdict = ?, by = ? WHERE key = ?", (self.keys[key], who, key))
        self.db.commit()

    def waiting(self, now: float | None = None) -> list[dict]:
        """What joined lately and hasn't been claimed, newest first."""
        rows = self.db.execute(f"SELECT {', '.join(self.FIELDS)} FROM arrivals WHERE verdict IN ('new', 'unknown') AND first_seen > ? "
                               "ORDER BY first_seen DESC LIMIT 200", ((now or time.time()) - ASK_FOR_SECONDS,))
        return [dict(zip(self.FIELDS, row)) for row in rows]


def key_of(item: dict) -> str:
    """What something is remembered by: its hardware address, or its network address when that's all there is."""
    return tidy_mac(item.get("mac")) or (f"at:{item['address']}" if item.get("address") else "")


def news(arrived: list[dict], link: str, now: float) -> tuple[str, list[Story]]:
    """What to say about things that have just joined: a subject, and a story for each. `where` in each is what it's connected to."""
    clock, page = lambda ts: time.strftime("%H:%M", time.localtime(ts)), f"{link}/#new" if link else ""
    if len(arrived) > MANY:
        names = ", ".join(item["name"] for item in arrived[:8]) + (f" and {len(arrived) - 8} more" if len(arrived) > 8 else "")
        story = Story(f"{len(arrived)} new devices on the network", f"Seen for the first time at {clock(now)}: {names}. So many at once usually means "
                      "Box Beacon has started looking somewhere new. If not, open New devices and see whose they are.", "news", page)
        return story.title, [story]
    stories = []
    for item in arrived:
        facts = [f"It joined at {clock(item.get('joined', now))}{' on ' + item['where'] if item.get('where') else ''}."]
        if item.get("address"):
            facts.append(f"Address {item['address']}.")
        if made_up(item["mac"]):
            facts.append("It hides its real address, as most phones do, so its maker isn't known.")
        facts.append("Is it yours? Open New devices and press It's ours or Don't know it.")
        stories.append(Story(f"New on the network: {item['name']}", " ".join(facts), "news", page))
    return stories[0].title + (f" and {len(arrived) - 1} more" if len(arrived) > 1 else ""), stories
