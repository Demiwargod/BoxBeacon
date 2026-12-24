"""
The outbox: everything Box Beacon has to send, kept until it has really gone.

What it does:
    Keeps each email, phone message and chat message in the database, and
    tries it again if it doesn't go. The internet being down is exactly when
    alerts matter, so they wait, and are tried again for up to a day.

    There's one queue for email, and one for each phone, Teams channel, Slack
    channel and webhook. They share a table, but each is tried on its own: if
    Slack is down, emails and phones aren't held up.

What uses it: app/main.py for email, and app/messages.py for everything else.
What it needs: the database from app/store.py, and something that sends one
message (app/mailer.py or app/messages.py).
"""

from __future__ import annotations

import sqlite3
import time

GIVE_UP_SECONDS = 24 * 3600
WAITS = (60, 120, 300, 600, 900, 1800)  # how long to wait after each failed try; the last is repeated
KEEP_SENT = 50  # how many sent messages to remember each way, for "last sent" in Settings
EMAIL_WAY = "email"


class NotSent(Exception):
    """Something that couldn't be sent. The message says what to do next. `worth_retrying` is False for a wrong setting."""

    def __init__(self, message: str, worth_retrying: bool = True):
        super().__init__(message)
        self.worth_retrying = worth_retrying


def make_table(db: sqlite3.Connection) -> None:
    """The table every queue shares. Up to 2.3 there was only email, so `way` is added to a table from then."""
    db.execute("CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, made REAL, address TEXT, subject TEXT, body TEXT, html TEXT, "
               "tries INTEGER, next_try REAL, sent REAL, problem TEXT)")
    if "way" not in {column[1] for column in db.execute("PRAGMA table_info(outbox)")}:
        db.execute(f"ALTER TABLE outbox ADD COLUMN way TEXT DEFAULT '{EMAIL_WAY}'")
    db.commit()


class Outbox:
    """What's waiting to go one way, kept in the database so a restart doesn't lose any of it."""

    def __init__(self, db: sqlite3.Connection, get_settings, sender, way: str = EMAIL_WAY):
        """`get_settings()` gives how to send, and whether it's "enabled". `sender(settings, address, subject, body, html)` sends one."""
        self.db, self.get_settings, self.sender, self.way = db, get_settings, sender, way
        make_table(db)

    def add(self, messages: list[tuple[str, str, str, str]], now: float | None = None) -> None:
        """Put messages in the queue: (address, subject, body, HTML). They go at the next look, within seconds."""
        now = now or time.time()
        self.db.executemany("INSERT INTO outbox (made, address, subject, body, html, tries, next_try, sent, problem, way) "
                            "VALUES (?,?,?,?,?,0,?,NULL,'',?)", [(now, *message, now, self.way) for message in messages])
        self.db.commit()

    async def send_due(self, now: float | None = None) -> int:
        """Try everything that's due. Returns how many went."""
        now, went = now or time.time(), 0
        conf = self.get_settings()
        if not conf["enabled"]:
            return 0
        # Old news (alerts were switched off, or Box Beacon was) would only worry people about things long over.
        self.db.execute("UPDATE outbox SET next_try = NULL WHERE way = ? AND sent IS NULL AND next_try IS NOT NULL AND made < ?", (self.way, now - GIVE_UP_SECONDS))
        self.db.commit()
        due = self.db.execute("SELECT id, made, address, subject, body, html, tries FROM outbox "
                              "WHERE way = ? AND sent IS NULL AND next_try IS NOT NULL AND next_try <= ? ORDER BY id LIMIT 50", (self.way, now)).fetchall()
        for number, made, address, subject, body, html, tries in due:
            try:
                await self.sender(conf, address, subject, body, html)
            except Exception as problem:
                expected = isinstance(problem, NotSent)
                words = str(problem) if expected else f"This couldn't be sent ({type(problem).__name__})."
                again = now + WAITS[min(tries, len(WAITS) - 1)]
                # Give up after a day. A wrong setting is tried again too, in case someone puts it right.
                self.db.execute("UPDATE outbox SET tries = ?, next_try = ?, problem = ? WHERE id = ?",
                                (tries + 1, again if again - made < GIVE_UP_SECONDS else None, words, number))
                self.db.commit()
                if expected:
                    break  # the rest would fail the same way: leave them for the next look
                print(f"[{self.way}] {type(problem).__name__}: {problem}")
                continue  # something odd about this one: it mustn't hold up the others
            self.db.execute("UPDATE outbox SET sent = ?, body = '', html = '', problem = '' WHERE id = ?", (now, number))
            self.db.commit()
            went += 1
        self.db.execute("DELETE FROM outbox WHERE way = ? AND sent IS NOT NULL AND id NOT IN "
                        "(SELECT id FROM outbox WHERE way = ? AND sent IS NOT NULL ORDER BY id DESC LIMIT ?)", (self.way, self.way, KEEP_SENT))
        self.db.execute("DELETE FROM outbox WHERE way = ? AND next_try IS NULL AND made < ?", (self.way, now - 7 * 86400))
        self.db.commit()
        return went

    def status(self) -> dict:
        """For Settings: the last one that went, how many are waiting, and what's stopping them (nothing, once a later one has gone)."""
        last = self.db.execute("SELECT sent, address, subject FROM outbox WHERE way = ? AND sent IS NOT NULL ORDER BY sent DESC LIMIT 1", (self.way,)).fetchone()
        waiting = self.db.execute("SELECT COUNT(*) FROM outbox WHERE way = ? AND sent IS NULL AND next_try IS NOT NULL", (self.way,)).fetchone()[0]
        stuck = self.db.execute("SELECT problem FROM outbox WHERE way = ? AND sent IS NULL AND problem != '' AND (next_try IS NOT NULL OR id > "
                                "(SELECT COALESCE(MAX(id), 0) FROM outbox WHERE way = ? AND sent IS NOT NULL)) ORDER BY id DESC LIMIT 1", (self.way, self.way)).fetchone()
        return {"last": dict(zip(("sent", "address", "subject"), last)) if last else None, "waiting": waiting,
                "problem": stuck[0] if stuck else ""}

    def forget(self) -> None:
        """This way of sending has been removed: drop what was waiting for it."""
        self.db.execute("DELETE FROM outbox WHERE way = ?", (self.way,))
        self.db.commit()
