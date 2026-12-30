"""
AI assistants that may look at what Box Beacon knows, and how each one gets in.

What it does:
    Lets an AI assistant ask questions at one address, /mcp, so it can work
    out what's going on. Each one has a long random key of its own, which works
    nowhere else and only ever looks. There are two ways to get one:

      * someone makes it in Settings, AI assistants, and pastes it in;
      * the assistant asks to sign in (app/assistant_sign_in.py). An admin says
        yes on a page here, and the key goes straight to the assistant.

    Only a key's fingerprint is kept (app/keys.py).

    Neither is a way in for ever. An assistant is connected for an hour, a day,
    a week, or until someone stops it, whichever was picked. After that it's
    still on the list but is told nothing, and Connect lets it look again
    without anything having to be done in the assistant.

    It also keeps each one to a sensible number of questions, and remembers
    what they asked since Box Beacon started, so people can see what was
    looked at.

What uses it: app/main.py (the login check), app/assistant_talk.py, app/assistant_sign_in.py and app/api_assistants.py.
What it needs: app/keys.py, and app/settings.py, where the list is saved.
"""

from __future__ import annotations

import time
from collections import deque

from .keys import Keys

ADDRESS = "/mcp"
START = "bba_"          # what every assistant's key begins with
A_MINUTE = 60           # questions each may ask in a minute. A long piece of work asks about twenty
MOST_REMEMBERED = 200   # lines in the list of what was looked at
SHOWN = 30              # and how many of them Settings shows
LASTS = {"hour": 3600, "day": 86400, "week": 7 * 86400, "always": None}   # how long one may stay connected, in seconds. None: until someone stops it
NOT_ALLOWED = "Box Beacon doesn't know this assistant. Add it in Settings, AI assistants, or let it sign in again."
ENDED = ("Nothing can be looked at now: this assistant isn't connected to Box Beacon at the moment. Tell the person you're helping to open Box Beacon, go to Settings, "
         "AI assistants, and press Connect beside your name. Then ask again. Nothing has to be pasted a second time.")


def until(lasts, now: float) -> float | None:
    """When a connection that starts now ends. None: when someone stops it."""
    if not isinstance(lasts, str) or lasts not in LASTS:
        raise ValueError("Choose how long it stays connected: an hour, a day, a week, or until you stop it.")
    return now + LASTS[lasts] if LASTS[lasts] else None


def connected(entry: dict, now: float) -> bool:
    """Whether one that's on the list may look at this moment."""
    ends = entry.get("until", 0)
    return ends is None or now < ends


class Assistants:
    """Who may ask, and what has been asked."""

    def __init__(self, settings):
        """The list is in settings.values["assistants"]."""
        self.settings = settings
        self.keys = Keys(settings, "assistants", START)
        self.looked: deque[dict] = deque(maxlen=MOST_REMEMBERED)   # newest last: {"ts", "who", "what", "about", "ok"}
        self.lately: dict[str, deque] = {}                         # who -> when each question of the last minute came

    def who(self, headers, now: float | None = None) -> dict | None:
        """Which assistant is asking: {"id", "name", "connected"}. None when it's nobody that was let in.

        One whose time is up is still known, so it can be told what to do about
        it. app/assistant_talk.py answers none of its questions.
        """
        entry = self.keys.whose(headers)
        return {"id": entry["id"], "name": entry["name"], "connected": connected(entry, now or time.time())} if entry else None

    # ------------------------------------------------------------------ what an admin decides
    def make(self, name: str, by: str, lasts: str, now: float | None = None, **also) -> tuple[dict, str]:
        """Add one, connected from now. Returns what's saved about it, and its key, which is never seen again."""
        return self.keys.make(name, by, until=until(lasts, now or time.time()), **also)

    def spare_name(self, name: str) -> str:
        """This name, or the first with a number after it that nobody has."""
        taken = {k["name"].casefold() for k in self.keys.all}
        return next(n for n in (name, *(f"{name[:36]} {i}" for i in range(2, 999))) if n.casefold() not in taken)

    def _one(self, ident: str) -> dict:
        """One that's on the list. KeyError if it isn't there."""
        entry = next((k for k in self.keys.all if k["id"] == ident), None)
        if not entry:
            raise KeyError(ident)
        return entry

    def connect(self, ident: str, lasts: str, now: float | None = None) -> None:
        """Let one that's on the list look again, or for a different time, starting now."""
        self._one(ident)["until"] = until(lasts, now or time.time())
        self.settings.save()

    def stop(self, ident: str, now: float | None = None) -> None:
        """Stop one from looking, at once. It stays on the list, so it can be connected again."""
        self._one(ident)["until"] = now or time.time()
        self.settings.save()

    def remove(self, ident: str) -> dict:
        """Take one off the list for good. KeyError if it isn't there."""
        return self.keys.remove(ident)

    # ------------------------------------------------------------------ keeping count
    def too_many(self, who: dict, now: float | None = None) -> bool:
        """Count one more question. True when that's more than anybody needs in a minute, and then it isn't counted."""
        now = now or time.time()
        times = self.lately.setdefault(who["id"], deque())
        while times and times[0] <= now - 60:
            times.popleft()
        if len(times) >= A_MINUTE:
            return True
        times.append(now)
        return False

    def note(self, who: dict, what: str, about: str = "", ok: bool = True, now: float | None = None) -> None:
        """Remember that something was looked at."""
        self.looked.append({"ts": now or time.time(), "who": who["name"], "what": what, "about": "".join(c for c in about if c.isprintable())[:80], "ok": ok})

    def view(self, now: float | None = None) -> dict:
        """What Settings shows: who may look, and the latest things looked at. Never a key."""
        now, saved = now or time.time(), {k["id"]: k for k in self.keys.all}
        return {"assistants": [{**k, "until": saved[k["id"]].get("until"), "connected": connected(saved[k["id"]], now), "where": saved[k["id"]].get("where", "")} for k in self.keys.view()],
                "looked": list(self.looked)[::-1][:SHOWN]}
