"""
Two-step sign-in: a code from your phone as well as your password.

What it does:
    Works with any authenticator app, such as Microsoft Authenticator, Google
    Authenticator or a password manager. The app and Box Beacon share a secret,
    set up once by scanning a code. From it and the time, both work out the same
    six digits, and they change every 30 seconds (the standard is RFC 6238).

      * Each code works once. Someone who sees it typed can't use it again.
      * Five wrong codes, or five minutes, and it's back to the password.
      * Twenty wrong codes in an hour, and only a recovery code gets into that
        account until some of them are an hour old. Without that, someone who
        had the password could try codes all day, and be lucky in the end.
      * Eight recovery codes are for a lost phone. Each works once too.

    It's for people who sign in with a password kept here, the main admin
    included. Microsoft and Cloudflare have their own second step. A program
    can't type a code, so with this on, one that used the name and password
    needs a key instead (Settings, Other programs).

What uses it: app/main.py (the sign-in pages) and app/api_people.py (turning it on and off).
What it needs: app/users.py, which keeps the secrets in users.json, readable only by Box Beacon.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

EVERY = 30              # seconds each code lasts
DIGITS = 6
EITHER_SIDE = 1         # codes before and after the current one that still count: clocks aren't perfect
MINUTES = 5             # to type a code, or to finish setting it up
MOST_WRONG = 5
MOST_WRONG_AN_HOUR = 20
MANY_RECOVERY = 8
LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"  # none that look like another


def code_at(secret: str, step: int) -> str:
    """The code for one half minute, counted from 1970."""
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    start = digest[-1] & 15
    return str((struct.unpack(">I", digest[start:start + 4])[0] & 0x7FFFFFFF) % 10 ** DIGITS).zfill(DIGITS)


def scrambled(code: str) -> str:
    """A recovery code as it's kept: it can be checked, but not read back."""
    return hashlib.sha256(tidy(code).encode()).hexdigest()


def tidy(code) -> str:
    """What someone typed, without the spaces and dashes people add."""
    return "".join(c for c in str(code or "").lower() if c.isalnum())[:40]


class StartAgain(Exception):
    """It took too long, or too many codes were wrong: back to the password."""


class TooManyCodes(Exception):
    """Too many wrong codes for this account in the last hour: only a recovery code will do for now."""


class TwoStep:
    """Everyone's second step. `who` is a person's id, or MAIN_ADMIN for the name in the .env file."""

    def __init__(self, users, off: bool = False):
        """`off` is the way back in for a main admin who has lost everything: a line in the .env file."""
        self.users, self.off = users, off
        self.waiting: dict[str, list] = {}      # someone whose password was right -> [who, keep signed in, until when, wrong codes so far]
        self.starting: dict[str, tuple] = {}    # who is setting it up -> (the new secret, until when)
        self.wrong: dict[str, list[float]] = {}  # who -> when their wrong codes were, in the last hour

    def _kept(self, who: str) -> dict:
        """What's saved for someone, or {} when it isn't on."""
        return self.users.main_two_step if who == "main" else (self.users.people.get(who) or {}).get("two_step") or {}

    def _keep(self, who: str, what: dict) -> None:
        """Save it."""
        if who == "main":
            self.users.main_two_step = what
        elif who in self.users.people:
            self.users.people[who]["two_step"] = what
        self.users.save()

    def set_up(self, who: str) -> bool:
        """True if this person has turned it on."""
        return bool(self._kept(who).get("secret"))

    def on(self, who: str) -> bool:
        """True if this person has to type a code now."""
        return not self.off and self.set_up(who)

    def recovery_left(self, who: str) -> int:
        """How many recovery codes they haven't used."""
        return len(self._kept(who).get("recovery", []))

    # ------------------------------------------------------------------ turning it on and off
    def start(self, who: str, name: str, now: float | None = None) -> tuple[str, str]:
        """Make a new secret. Returns it, and the address an authenticator app reads from the QR code."""
        secret = base64.b32encode(secrets.token_bytes(20)).decode()
        self.starting[who] = (secret, (now or time.time()) + 2 * MINUTES * 60)
        label = quote(f"Box Beacon:{name}")
        return secret, f"otpauth://totp/{label}?secret={secret}&issuer={quote('Box Beacon')}&algorithm=SHA1&digits={DIGITS}&period={EVERY}"

    def confirm(self, who: str, code: str, now: float | None = None) -> list[str]:
        """Turn it on, once they've shown their app gives the right code. Returns the recovery codes, which are never shown again."""
        now = now or time.time()
        secret, until = self.starting.get(who, ("", 0))
        if now > until:
            raise ValueError("That took too long. Start again and scan the new code.")
        step = self._matching(secret, code, 0, now)
        if step is None:
            raise ValueError("That code isn't right. Check the phone's clock sets itself, then type the newest code.")
        codes = ["-".join("".join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(2)) for _ in range(MANY_RECOVERY)]
        del self.starting[who]
        self._keep(who, {"secret": secret, "last": step, "recovery": [scrambled(c) for c in codes]})
        return codes

    def stop(self, who: str) -> None:
        """Turn it off."""
        self._keep(who, {})

    # ------------------------------------------------------------------ signing in
    @staticmethod
    def _matching(secret: str, code: str, last: int, now: float) -> int | None:
        """Which half minute a code belongs to, or None if it's wrong or has been used."""
        given, here = tidy(code), int(now // EVERY)
        found = None
        for step in range(here - EITHER_SIDE, here + EITHER_SIDE + 1):  # every one is looked at, so the time it takes gives nothing away
            if hmac.compare_digest(code_at(secret, step), given) and step > last:
                found = step
        return found

    def check(self, who: str, code: str, now: float | None = None) -> bool:
        """True if this is the right code now, or a recovery code that hasn't been used. Either way it can't be used again."""
        kept, now = self._kept(who), now or time.time()
        if not kept.get("secret"):
            return False
        # A recovery code always works. There are far too many of those to guess one, so an attacker can't shut anyone out.
        if (used := scrambled(code)) in kept.get("recovery", []):
            self._keep(who, {**kept, "recovery": [c for c in kept["recovery"] if c != used]})
            return True
        lately = self.wrong[who] = [at for at in self.wrong.get(who, []) if now - at < 3600]
        if len(lately) >= MOST_WRONG_AN_HOUR:
            raise TooManyCodes
        step = self._matching(kept["secret"], code, kept.get("last", 0), now)
        if step is None:
            lately.append(now)
            return False
        self._keep(who, {**kept, "last": step})
        return True

    def ask(self, who: str, keep: bool, now: float | None = None) -> str:
        """Their password was right. Returns a token that stands for that while they find their phone."""
        now = now or time.time()
        self.waiting = {token: w for token, w in self.waiting.items() if w[2] > now}
        while len(self.waiting) >= 1000:
            self.waiting.pop(next(iter(self.waiting)))
        token = secrets.token_urlsafe(32)
        self.waiting[token] = [who, keep, now + MINUTES * 60, 0]
        return token

    def answer(self, token: str, code: str, now: float | None = None) -> tuple[str, bool] | None:
        """(who, keep signed in) if the code is right, or None if it's wrong and they may try again. Raises StartAgain when they may not."""
        now, waiting = now or time.time(), self.waiting.get(token)
        if not waiting or waiting[2] < now or not self.on(waiting[0]):
            self.waiting.pop(token, None)
            raise StartAgain
        if self.check(waiting[0], code, now):
            del self.waiting[token]
            return waiting[0], waiting[1]
        waiting[3] += 1
        if waiting[3] >= MOST_WRONG:
            del self.waiting[token]
            raise StartAgain
        return None
