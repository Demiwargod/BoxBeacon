"""
Keys for other programs and for AI assistants: a way to read Box Beacon without anyone's password.

What it does:
    Makes a long random key for each program that's allowed to read what Box
    Beacon knows: a dashboard, a help desk, a script. Only its fingerprint is
    kept, so the key is shown once and can't be read back. A key can only look,
    never change anything. Taking it away works at once.

    There are two lists, and a key from one is no use for the other: programs
    read the addresses under /api/v1/, and assistants ask at /mcp
    (app/assistants.py).

What uses it: app/main.py (the login check), app/api_outside.py and app/assistants.py.
What it needs: app/settings.py, where the fingerprints are saved.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time

START = "bb_"
MOST_KEYS = 50
OPEN_TO_KEYS = "/api/v1/"


def fingerprint(key: str) -> str:
    """What's kept of a key. The key is 32 random characters, so there's no guessing it from this."""
    return hashlib.sha256(key.encode()).hexdigest()


class Keys:
    """The keys there are, and when each was last used."""

    def __init__(self, settings, place: str = "keys", start: str = START):
        """They're in settings.values[place], and every key begins with `start`."""
        self.settings, self.place, self.start = settings, place, start
        self.used: dict[str, float] = {}  # key id -> when it was last used, since Box Beacon started

    @property
    def all(self) -> list[dict]:
        """Every key as it's saved: {"id", "name", "print", "end", "made", "by"}."""
        return self.settings.values[self.place]["all"]

    def make(self, name: str, by: str, **also) -> tuple[dict, str]:
        """A new key. Returns what's saved about it, with anything in `also` beside it, and the key itself, which is never seen again."""
        name = " ".join(str(name or "").split())
        if not 1 <= len(name) <= 40 or re.search(r"[\x00-\x1f<>]", name):
            raise ValueError("Give it a name of 1 to 40 characters that says what will use it, e.g. Grafana.")
        if any(k["name"].casefold() == name.casefold() for k in self.all):
            raise ValueError(f"There's already a key called {name}. Remove that one first, or choose another name.")
        if len(self.all) >= MOST_KEYS:
            raise ValueError(f"You can have up to {MOST_KEYS} keys. Remove one that isn't used.")
        key = self.start + secrets.token_urlsafe(24)
        entry = {"id": "k-" + secrets.token_hex(4), "name": name, "print": fingerprint(key), "end": key[-4:], "made": time.time(), "by": by, **also}
        self.all.append(entry)
        self.settings.save()
        return entry, key

    def remove(self, ident: str) -> dict:
        """Take a key away. KeyError if it isn't there."""
        entry = next((k for k in self.all if k["id"] == ident), None)
        if not entry:
            raise KeyError(ident)
        self.all.remove(entry)
        self.settings.save()
        return entry

    def whose(self, headers) -> dict | None:
        """The key a request carries, as "Authorization: Bearer bb_..." or "X-Api-Key: bb_...", or None."""
        given = headers.get("x-api-key", "")
        bearer = headers.get("authorization", "")
        if not given and bearer.lower().startswith("bearer "):
            given = bearer[7:].strip()
        if not given.startswith(self.start):
            return None
        wanted = fingerprint(given)
        entry = next((k for k in self.all if hmac.compare_digest(k["print"], wanted)), None)
        if entry:
            self.used[entry["id"]] = time.time()
        return entry

    def view(self) -> list[dict]:
        """The list for Settings. Never a key, only its last four characters."""
        return [{**{part: k[part] for part in ("id", "name", "end", "made", "by")}, "used": self.used.get(k["id"])} for k in self.all]
