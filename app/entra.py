"""
Signing in with Microsoft Entra ID (work or school accounts), on site.

What it does:
    Lets people sign in to Box Beacon's local HTTPS address with their
    Microsoft work account, the same one they use for Outlook and Teams, so
    they don't need the Box Beacon password. It uses OpenID Connect, the
    standard way websites "Sign in with Microsoft":

      1. Box Beacon sends the browser to Microsoft's sign-in page, with three
         random values it remembers: `state` (to know the answer is for this
         sign-in), `nonce` (to know the pass was made for this sign-in) and a
         PKCE code (so a stolen answer is useless to anyone else). The browser
         also gets a short-lived cookie, so the answer only counts in the
         browser that asked: nobody can be sent a link that signs them in as
         someone else.
      2. Microsoft signs the person in and sends the browser back to
         /auth/entra/callback with a one-time code.
      3. Box Beacon swaps the code for an ID token, a pass signed by Microsoft,
         and checks it: Microsoft's signature, made for this app, from your
         organisation, not expired, and the nonce matches.
      4. If the person is allowed (anyone in your organisation, or only the
         emails and domains listed in Settings), Box Beacon gives the browser
         a session cookie that lasts 12 hours.

    Sessions are kept in memory, so restarting Box Beacon signs everyone out;
    with Microsoft signing them straight back in, that's a few seconds.

What uses it: app/main.py (the /auth/ pages and the login check).
What it needs: an app registration in Microsoft Entra (tenant ID, client ID
and a client secret, typed into Settings), httpx to talk to Microsoft, and
PyJWT to check Microsoft's signature.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urlencode

import httpx
import jwt

LOGIN = "https://login.microsoftonline.com"
TENANT_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
PENDING_SECONDS = 600  # a sign-in must be finished within 10 minutes
SESSION_SECONDS = 12 * 3600
MAX_PENDING = 200
MAX_SESSIONS = 500
COOKIE = "bb_session"
STARTED_COOKIE = "bb_signing_in"  # shows that a browser is the one that started a sign-in
CLOCK_LEEWAY_SECONDS = 60


class SignInRefused(Exception):
    """A sign-in that didn't work. The message says what to do next, in plain words."""


def check_allowed(given) -> list[str]:
    """Check the list of who may sign in: emails (sam@example.com) or whole domains (@example.com).

    An empty list means anyone in your organisation's Entra directory.
    """
    text = given if isinstance(given, str) else "\n".join(map(str, given)) if isinstance(given, list) else ""
    allowed: list[str] = []
    for part in re.split(r"[\s,;]+", text.strip().lower()):
        if not part:
            continue
        if not re.fullmatch(r"([a-z0-9._%+'-]+)?@[a-z0-9.-]+\.[a-z]{2,}", part):
            raise ValueError(f"'{part}' is not an email address or a domain. "
                             "Use sam@example.com for one person or @example.com for everyone at that domain.")
        if part not in allowed:
            allowed.append(part)
    if len(allowed) > 200:
        raise ValueError("Use up to 200 emails or domains.")
    return allowed


def is_allowed(email: str, allowed: list[str]) -> bool:
    """True if this email may sign in: the list is empty, or it holds the email or its @domain."""
    email = email.lower()
    return not allowed or email in allowed or ("@" + email.rpartition("@")[2]) in allowed


def _pkce() -> tuple[str, str]:
    """A PKCE pair: the secret we keep, and its SHA-256 we send to Microsoft first."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


@dataclass
class Pending:
    """A sign-in that has started but not come back from Microsoft yet."""

    nonce: str
    verifier: str
    redirect_uri: str
    then: str
    browser: str  # the STARTED_COOKIE of the browser that started it
    started: float = field(default_factory=time.time)


class EntraSignIn:
    """Microsoft Entra sign-in for one app registration."""

    def __init__(self, tenant: str, client_id: str, client_secret: str, allowed: list[str],
                 http: httpx.AsyncClient | None = None, key_lookup: Callable[[str], object] | None = None):
        """Set up sign-in. Tests swap in their own `http` (Microsoft's token answer) and `key_lookup`."""
        self.tenant, self.client_id, self.client_secret = tenant, client_id, client_secret
        self.allowed = allowed
        self.http = http
        if key_lookup is None:
            keys = jwt.PyJWKClient(f"{LOGIN}/{tenant}/discovery/v2.0/keys", cache_keys=True)
            key_lookup = lambda token: keys.get_signing_key_from_jwt(token).key  # noqa: E731
        self.key_lookup = key_lookup
        self.pending: dict[str, Pending] = {}

    # ------------------------------------------------------------ step 1: off to Microsoft
    def start(self, redirect_uri: str, then: str, browser: str) -> str:
        """Begin a sign-in. Returns the Microsoft address to send the browser to. `browser` is the value of its STARTED_COOKIE."""
        self._tidy()
        state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        verifier, challenge = _pkce()
        # Only ever return to a page on this Box Beacon, never another site.
        then = then if then.startswith("/") and not then.startswith("//") else "/"
        self.pending[state] = Pending(nonce, verifier, redirect_uri, then, browser)
        query = urlencode({"client_id": self.client_id, "response_type": "code", "redirect_uri": redirect_uri,
                           "response_mode": "query", "scope": "openid profile email", "state": state,
                           "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256",
                           "prompt": "select_account"})
        return f"{LOGIN}/{self.tenant}/oauth2/v2.0/authorize?{query}"

    def _tidy(self) -> None:
        """Forget sign-ins that were never finished, and keep the list short."""
        now = time.time()
        self.pending = {s: p for s, p in self.pending.items() if now - p.started < PENDING_SECONDS}
        while len(self.pending) >= MAX_PENDING:
            self.pending.pop(next(iter(self.pending)))

    # ------------------------------------------------------------ steps 2 and 3: back from Microsoft
    async def finish(self, code: str, state: str, browser: str) -> tuple[str, str]:
        """Finish a sign-in in the browser that started it. Returns (email, page to go to). Raises SignInRefused with what to do next."""
        pending = self.pending.pop(state or "", None)
        same = pending is not None and secrets.compare_digest(pending.browser.encode(), browser.encode(errors="replace"))
        if not same or time.time() - pending.started > PENDING_SECONDS:
            raise SignInRefused("This sign-in had expired or wasn't started here. Start again from the Box Beacon page.")
        if not code:
            raise SignInRefused("Microsoft didn't send a sign-in code. Start again from the Box Beacon page.")
        token = await self._swap(code, pending)
        # The first check fetches Microsoft's keys, so it gets its own thread and nobody else has to wait.
        claims = await asyncio.to_thread(self._check, token, pending.nonce)
        email = str(claims.get("email") or claims.get("preferred_username") or "").lower()
        if not email:
            raise SignInRefused("Microsoft didn't say who you are. Ask your administrator to check the app "
                                "registration includes the email claim.")
        if not is_allowed(email, self.allowed):
            raise SignInRefused(f"{email} isn't on this Box Beacon's list of people who may sign in. "
                                "Ask whoever looks after Box Beacon to add you in Settings → Sign-in on site.")
        return email, pending.then

    async def _swap(self, code: str, pending: Pending) -> str:
        """Swap Microsoft's one-time code for an ID token, proving it's us with the client secret and PKCE."""
        form = {"client_id": self.client_id, "client_secret": self.client_secret, "grant_type": "authorization_code",
                "code": code, "redirect_uri": pending.redirect_uri, "code_verifier": pending.verifier,
                "scope": "openid profile email"}
        client = self.http or httpx.AsyncClient(timeout=15)
        try:
            answer = await client.post(f"{LOGIN}/{self.tenant}/oauth2/v2.0/token", data=form)
        except httpx.HTTPError as err:
            raise SignInRefused(f"Box Beacon couldn't reach Microsoft ({type(err).__name__}). "
                                "Check this Box Beacon can reach the internet, then try again.") from None
        finally:
            if self.http is None:
                await client.aclose()
        body = answer.json() if answer.headers.get("content-type", "").startswith("application/json") else {}
        if answer.status_code != 200 or "id_token" not in body:
            reason = str(body.get("error_description") or body.get("error") or f"answer {answer.status_code}")
            code_name = reason.split(":")[0].strip()
            hint = ("The client secret is wrong or has expired: make a new one in Entra and save it in Settings."
                    if "AADSTS7000215" in code_name or "AADSTS7000222" in code_name else
                    "Check the tenant ID, client ID and client secret in Settings → Sign-in on site.")
            raise SignInRefused(f"Microsoft refused the sign-in ({code_name[:40]}). {hint}")
        return body["id_token"]

    def _check(self, token: str, nonce: str) -> dict:
        """Check the ID token is genuine, for this app, from your organisation, current, and for this sign-in."""
        try:
            claims = jwt.decode(token, self.key_lookup(token), algorithms=["RS256"], audience=self.client_id,
                                issuer=f"{LOGIN}/{self.tenant}/v2.0", leeway=CLOCK_LEEWAY_SECONDS,
                                options={"require": ["exp", "iat", "aud", "iss", "nonce"]})
        except Exception as err:  # any problem at all means "not signed in"
            print(f"[entra] pass refused: {type(err).__name__}")
            raise SignInRefused("Microsoft's sign-in pass didn't check out. Start again; if it keeps happening, "
                                "check the tenant ID and client ID in Settings.") from None
        if claims.get("nonce") != nonce or claims.get("tid") != self.tenant:
            raise SignInRefused("That sign-in pass wasn't for this sign-in. Start again from the Box Beacon page.")
        return claims


class Sessions:
    """Who is signed in with Microsoft: a random cookie value for each browser, kept in memory."""

    def __init__(self):
        self.active: dict[str, tuple[str, float]] = {}

    def open(self, email: str, now: float | None = None) -> str:
        """Start a session; returns the cookie value."""
        now = now or time.time()
        self.active = {k: v for k, v in self.active.items() if v[1] > now}
        while len(self.active) >= MAX_SESSIONS:
            self.active.pop(next(iter(self.active)))
        value = secrets.token_urlsafe(32)
        self.active[value] = (email, now + SESSION_SECONDS)
        return value

    def who(self, value: str, now: float | None = None) -> str | None:
        """The email signed in with this cookie value, or None if it's unknown or ran out."""
        found = self.active.get(value or "")
        if found is None:
            return None
        if found[1] <= (now or time.time()):
            self.active.pop(value, None)
            return None
        return found[0]

    def close(self, value: str) -> None:
        """Sign this browser out."""
        self.active.pop(value or "", None)

    def close_all(self) -> None:
        """Sign everyone out (after the sign-in settings change)."""
        self.active = {}
