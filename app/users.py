"""
Users and roles: who can sign in, and what each of them may do.

What it does:
    Keeps the list of people in users.json in the data folder. Each has a
    name, an email (for signing in with Microsoft or Cloudflare), a password
    (for signing in with a name and password), or both, and one role:

        admin    everything
        power    sees everything but Settings; can comment on, resolve and mute
                 issues, and use maintenance windows
        reader   sees everything but Settings; can't change anything

    The name and password in the .env file always work and are always an admin,
    so nobody can be locked out by a mistake in this list. If the file is ever
    damaged they're the only way in until it's put right: starting again with an
    empty list would make everyone an admin.

    Until the first person is added, everyone who can sign in is an admin, as
    in earlier versions. Adding the first person switches roles on, and whoever
    does it is added as an admin too, so they can't lock themselves out.

    What each role may do is decided by may() below, for every request, on the
    server. The dashboard also hides buttons people can't use, but that is only
    to be tidy: it is not what keeps them out.

    SavedSessions remembers which browsers are signed in with a password, and
    SlowDown makes each wrong password take longer than the last, and stops a
    program trying lots of them at the same moment.

What uses it: app/main.py (the login check, and Settings → Users and roles).
What it needs: app/passwords.py and app/files.py, and a data folder it can write to.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import secrets
import time
from contextlib import contextmanager
from pathlib import Path

from .files import read_json, write_private
from .passwords import check_password, make_hash, matches

ROLES = {"admin": "Admin", "power": "Power user", "reader": "Reader"}
MAX_PEOPLE = 200
NAME = re.compile(r"^[^\x00-\x1f<>:]{1,40}$")  # no colon: a browser's login header uses it to separate name and password
EMAIL = re.compile(r"^[a-z0-9._%+'-]+@[a-z0-9.-]+\.[a-z]{2,}$")

# The dashboard's data that anyone signed in may read. Anything not listed here is for
# admins only, so a new page is private until it is added on purpose.
READABLE = ("/api/state", "/api/events", "/api/history/", "/api/issues", "/api/maintenance",
            "/api/certificates", "/api/scan", "/api/cloud/", "/api/network/", "/api/containers", "/api/patches", "/api/internet", "/api/reports/", "/api/export/", "/api/v1/", "/api/too-old", "/api/reported/", "/api/building", "/api/me")
# What a power user may also change.
POWER_CHANGES = ("/api/issues", "/api/mutes", "/api/maintenance", "/api/patches", "/api/arrivals", "/api/internet/test", "/api/too-old/", "/api/notes/", "/api/building/places", "/api/building/names")


def may(role: str, method: str, path: str) -> bool:
    """True if someone with this role may make this request."""
    if role == "admin":
        return True
    looking = method in ("GET", "HEAD", "OPTIONS")
    if not path.startswith("/api/"):
        return looking  # the page itself and its own files
    if path.startswith("/api/me/") or path == "/api/reported":
        return True  # anyone may change how they sign in themselves, and anyone may say that something is broken
    if looking:
        return path.startswith(READABLE)
    return role == "power" and path.startswith(POWER_CHANGES)


class Users:
    """The people who may sign in, read from and written to users.json."""

    def __init__(self, data_dir: str | Path):
        """Load the list, or start with nobody in it."""
        self.path = Path(data_dir) / "users.json"
        self.people: dict[str, dict] = {}
        self.main_two_step: dict = {}  # the main admin's second step (app/two_step.py). Everyone else's is kept with them
        self.new_people = "reader"  # what happens to someone new from Microsoft or Cloudflare: "reader" or "refuse"
        saved, self.damaged = read_json(self.path)
        try:
            self.people = {p["id"]: {"email": "", "password": "", **p, "name": str(p["name"]), "role": p["role"] if p["role"] in ROLES else "reader"}
                           for p in saved.get("people", [])}
        except (KeyError, TypeError):
            self.damaged = True
        if self.damaged:
            print("[users] the list of people can't be used, so only the name and password in the .env file work. Sign in with those and add people again.")
        self.main_two_step = saved["main_two_step"] if isinstance(saved.get("main_two_step"), dict) else {}
        self.new_people = "refuse" if self.damaged or saved.get("new_people") == "refuse" else "reader"
        self.checked: dict[str, str] = {}  # logins already checked, so scrypt isn't run for every picture on a page
        self._pepper = secrets.token_bytes(32)
        self._nobody = make_hash(secrets.token_hex(16))  # a password that nobody has: see by_password()

    def save(self) -> None:
        """Write the list, readable only by Box Beacon."""
        write_private(self.path, json.dumps({"new_people": self.new_people, "people": list(self.people.values()), "main_two_step": self.main_two_step}, indent=2))
        self.damaged = False
        self.checked.clear()  # a changed password or a removed person takes effect at once

    @property
    def switched_on(self) -> bool:
        """True once anyone has been added: before that, everyone who can sign in is an admin."""
        return bool(self.people) or self.damaged

    # ------------------------------------------------------------------ signing in
    def _login(self, name: str, password: str) -> str:
        """A name and password as one scrambled line, to look up in `checked`."""
        return hmac.new(self._pepper, f"{name.casefold()}\n{password}".encode(errors="replace"), hashlib.sha256).hexdigest()

    def checked_before(self, name: str, password: str) -> dict | None:
        """The person with this name and password, if they've signed in with it since Box Beacon started. This is quick."""
        return self.people.get(self.checked.get(self._login(name, password), ""))

    def by_password(self, name: str, password: str) -> dict | None:
        """The person with this name and password, or None. This is slow on purpose.

        A name that isn't on the list is refused just as slowly as a wrong
        password, or the time it takes would tell someone which names are real.
        """
        login = self._login(name, password)
        known = self.people.get(self.checked.get(login, ""))
        if known:
            return known
        person = next((p for p in self.people.values() if p["password"] and p["name"].casefold() == name.casefold()), None)
        kept = person["password"] if person else self._nobody
        right = matches(password, kept)
        if not person or not right or person["password"] != kept:  # it may have been changed while this was being checked
            return None
        self.checked[login] = person["id"]
        return person

    def by_email(self, email: str) -> dict | None:
        """The person with this email, or None."""
        email = email.casefold()
        return next((p for p in self.people.values() if p["email"] and p["email"] == email), None)

    def role_for_email(self, email: str) -> str | None:
        """The role of someone Microsoft or Cloudflare let in, or None if they may not use Box Beacon."""
        if not self.switched_on:
            return "admin"
        person = self.by_email(email)
        if person:
            return person["role"]
        return "reader" if self.new_people == "reader" else None

    def seen(self, person_id: str, via: str, now: float | None = None) -> None:
        """Note when someone was last here, writing to disk at most every 10 minutes for each person."""
        person, now = self.people.get(person_id), now or time.time()
        if person and (now - (person.get("last_seen") or 0) > 600 or person.get("via") != via):
            person.update(last_seen=now, via=via)
            checked = dict(self.checked)
            try:
                self.save()
            except OSError as problem:  # a full disk, say: no reason to refuse them the page
                print(f"[users] couldn't note who was here: {problem}")
            self.checked = checked  # nothing about their login changed

    # ------------------------------------------------------------------ the list
    def _check(self, name: str, email: str, role: str, except_id: str = "") -> tuple[str, str]:
        """Check a person's details, or raise ValueError saying what to change."""
        name, email = str(name or "").strip(), str(email or "").strip().casefold()
        if not NAME.match(name):
            raise ValueError("Give them a name of 1 to 40 characters, without a colon, e.g. Sam.")
        if email and not EMAIL.match(email):
            raise ValueError(f"'{email}' isn't an email address. Use one like sam@example.com, or leave it empty.")
        if not isinstance(role, str) or role not in ROLES:
            raise ValueError("Choose a role: Admin, Power user or Reader.")
        for other in self.people.values():
            if other["id"] == except_id:
                continue
            if other["name"].casefold() == name.casefold():
                raise ValueError(f"There is already someone called {other['name']}. Add a surname or an initial.")
            if email and other["email"] == email:
                raise ValueError(f"{other['name']} already has that email.")
        return name, email

    def add(self, name: str, email: str, role: str, password: str = "", main_admin: str = "") -> dict:
        """Add someone. They need an email (for Microsoft or Cloudflare), a password, or both."""
        name, email = self._check(name, email, role)
        if main_admin and name.casefold() == main_admin.casefold():
            raise ValueError(f"{main_admin} is the main admin, set in the .env file. Choose another name.")
        if not email and not password:
            raise ValueError("Give them an email to sign in with Microsoft or Cloudflare, a password, or both.")
        if len(self.people) >= MAX_PEOPLE:
            raise ValueError(f"You can add up to {MAX_PEOPLE} people. Remove someone who has left first.")
        person = {"id": "u-" + secrets.token_hex(6), "name": name, "email": email, "role": role,
                  "password": make_hash(check_password(password)) if password else "",
                  "added": time.time(), "last_seen": None, "via": ""}
        self.people[person["id"]] = person
        self.save()
        return person

    def change(self, person_id: str, name: str, email: str, role: str, password: str = "") -> dict:
        """Change someone's details. An empty password box keeps the one they have."""
        person = self.people.get(person_id)
        if not person:
            raise KeyError(person_id)
        name, email = self._check(name, email, role, except_id=person_id)
        if password:
            password = make_hash(check_password(password))
        if not email and not (password or person["password"]):
            raise ValueError("Without an email or a password they couldn't sign in. Fill in one of them.")
        person.update(name=name, email=email, role=role, password=password or person["password"])
        self.save()
        return person

    def remove(self, person_id: str) -> dict:
        """Remove someone. They're signed out at once."""
        person = self.people.pop(person_id, None)
        if not person:
            raise KeyError(person_id)
        self.save()
        return person

    def set_new_people(self, what: str) -> None:
        """Choose what happens when Microsoft or Cloudflare lets in someone who isn't on the list."""
        if what not in ("reader", "refuse"):
            raise ValueError("Choose whether someone new is a Reader or is refused.")
        self.new_people = what
        self.save()

    def view(self) -> list[dict]:
        """The list for Settings. Never a password or its hash, only whether there is one."""
        return [{"id": p["id"], "name": p["name"], "email": p["email"], "role": p["role"],
                 "has_password": bool(p["password"]), "two_step": bool((p.get("two_step") or {}).get("secret")), "last_seen": p.get("last_seen"), "via": p.get("via", "")}
                for p in sorted(self.people.values(), key=lambda p: p["name"].casefold())]


MAIN_ADMIN = "main"               # who a session belongs to when it's the name and password in the .env file
SESSION_SECONDS = 12 * 3600       # a working day
KEEP_SECONDS = 30 * 86400         # with "Keep me signed in" ticked
MAX_SESSIONS = 1000


class SavedSessions:
    """Browsers signed in with a password.

    Each browser holds a long random value in a cookie. Only its hash is saved,
    so the file can't be used to sign in, and sessions survive an update.
    """

    def __init__(self, data_dir: str | Path, main_login: str = ""):
        """Load the sessions that haven't run out.

        `main_login` is the name and password in the .env file. When either has
        changed since last time, browsers signed in with the old ones are signed out.
        """
        self.path = Path(data_dir) / "sessions.json"
        self.active: dict[str, list] = {}  # hash of the cookie -> [who, when it runs out]
        saved, _ = read_json(self.path)
        self.main_login = str(saved.get("main_login") or "")  # scrambled, like every password
        try:
            self.active = {k: [str(who), float(until)] for k, (who, until) in saved["browsers"].items() if until > time.time()}
        except (KeyError, AttributeError, TypeError, ValueError):
            pass  # nobody was signed in
        if main_login and not matches(main_login, self.main_login):
            self.active = {k: v for k, v in self.active.items() if v[0] != MAIN_ADMIN}
            self.main_login = make_hash(main_login)
            self._save()

    @staticmethod
    def _hash(cookie: str) -> str:
        return hashlib.sha256(cookie.encode()).hexdigest()

    def _save(self) -> None:
        """Write the list, readable only by Box Beacon."""
        write_private(self.path, json.dumps({"main_login": self.main_login, "browsers": self.active}))

    def open(self, who: str, keep: bool, now: float | None = None) -> tuple[str, int]:
        """Sign a browser in. Returns the cookie's value and how many seconds it lasts."""
        now, lasts = now or time.time(), KEEP_SECONDS if keep else SESSION_SECONDS
        self.active = {k: v for k, v in self.active.items() if v[1] > now}
        while len(self.active) >= MAX_SESSIONS:
            self.active.pop(next(iter(self.active)))
        cookie = secrets.token_urlsafe(32)
        self.active[self._hash(cookie)] = [who, now + lasts]
        self._save()
        return cookie, lasts

    def who(self, cookie: str, now: float | None = None) -> str | None:
        """Who this cookie belongs to, or None if it's unknown or has run out."""
        found = self.active.get(self._hash(cookie)) if cookie else None
        return found[0] if found and found[1] > (now or time.time()) else None

    def close(self, cookie: str) -> None:
        """Sign this browser out."""
        if self.active.pop(self._hash(cookie or ""), None):
            self._save()

    def close_for(self, who: str, except_cookie: str = "") -> None:
        """Sign someone out everywhere (removed, or a new password), except perhaps the browser they're using."""
        keep = self._hash(except_cookie)
        kept = {k: v for k, v in self.active.items() if v[0] != who or k == keep}
        if len(kept) != len(self.active):
            self.active = kept
            self._save()


class TooManyTries(Exception):
    """So many passwords are being tried at this moment that it can only be a program guessing."""


class SlowDown:
    """Makes guessing passwords hopeless without ever locking anyone out.

    Each wrong password from an address waits longer before it's answered, up
    to 5 seconds. A lock-out would be worse: inside Docker everyone can look
    like the same address, so one person's mistakes would shut out the office.

    An address can be made up, so wrong ones from everywhere count a little too:
    someone who claims a new address each time soon waits as long as anyone. A
    right password never waits.

    Waiting is no use against a program that tries hundreds at the same moment,
    and checking them all would keep a small machine from anything else. So only
    a few can be tried at once, counting those still waiting to hear they're
    wrong, and the rest aren't looked at.
    """

    MOST = 1000   # addresses remembered
    AT_ONCE = 20  # more than any office ever has signing in at the same moment

    def __init__(self):
        """Nobody has tried anything yet."""
        self.wrong: dict[str, tuple[int, float]] = {}  # address -> (how many wrong, when the last was)
        self.trying = 0                                # passwords being checked, or waiting to be told they're wrong

    @contextmanager
    def one_try(self):
        """Hold one of the places while a password is checked and, if it's wrong, made to wait. Raises TooManyTries when they're all taken."""
        if self.trying >= self.AT_ONCE:
            raise TooManyTries
        self.trying += 1
        try:
            yield
        finally:
            self.trying -= 1

    async def after_wrong(self, address: str, now: float | None = None) -> None:
        """Count a wrong password and wait."""
        now = now or time.time()
        self.wrong = {a: seen for a, seen in self.wrong.items() if now - seen[1] < 900}
        count = self.wrong.pop(address, (0, 0.0))[0] + 1
        self.wrong[address] = (count, now)
        while len(self.wrong) > self.MOST:
            self.wrong.pop(next(iter(self.wrong)))
        everywhere = sum(times for times, _ in self.wrong.values())
        await asyncio.sleep(min(5.0, 0.4 * max(count, everywhere / 5)))

    def right(self, address: str) -> None:
        """A right password: start counting again."""
        self.wrong.pop(address, None)
