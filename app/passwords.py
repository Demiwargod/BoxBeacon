"""
Passwords, kept so nobody can read them back.

What it does:
    Turns a password into a scrambled "hash" that can be checked but not
    undone, using scrypt, which comes with Python. scrypt is slow and uses a
    lot of memory on purpose: signing in once takes a moment, but trying
    millions of guesses against a stolen file would take years.

    Each password gets its own random "salt" mixed in, so two people with the
    same password have different hashes.

What uses it: app/users.py.
What it needs: nothing else.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

MIN_LENGTH = 12
MAX_LENGTH = 200
# The cost of each try. 2**14 with 8 blocks uses 16 MB and takes a Pi a fraction of a second.
COST, BLOCK, PARALLEL = 2 ** 14, 8, 1


def check_password(password: str) -> str:
    """Return the password if it's good enough to use, or raise ValueError saying what to change."""
    password = str(password or "")
    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        raise ValueError(f"Use a password of {MIN_LENGTH} characters or more. Three random words work well.")
    if len(set(password)) < 5:
        raise ValueError("That password repeats the same few characters. Use a mix, such as three random words.")
    return password


def _scramble(password: str, salt: bytes, cost: int) -> bytes:
    """The slow part: password and salt in, 32 scrambled bytes out."""
    return hashlib.scrypt(password.encode(), salt=salt, n=cost, r=BLOCK, p=PARALLEL, dklen=32, maxmem=64 * 1024 * 1024)


def make_hash(password: str) -> str:
    """The text to keep instead of the password: "scrypt$cost$salt$hash"."""
    salt = secrets.token_bytes(16)
    return "$".join(["scrypt", str(COST), base64.b64encode(salt).decode(),
                     base64.b64encode(_scramble(password, salt, COST)).decode()])


def matches(password: str, kept: str) -> bool:
    """True if this is the password the kept text was made from."""
    try:
        kind, cost, salt, wanted = kept.split("$")
        if kind != "scrypt" or len(password) > MAX_LENGTH:
            return False
        given = _scramble(password, base64.b64decode(salt), int(cost))
        # compare_digest takes the same time however much of it is right.
        return hmac.compare_digest(given, base64.b64decode(wanted))
    except ValueError:
        return False
