"""
Single sign-on through Cloudflare Access.

What it does:
    When Box Beacon sits behind a Cloudflare Access application, Cloudflare
    signs people in (for example with a one-time code sent to their email)
    and then adds a signed pass to every request it forwards, in the
    `Cf-Access-Jwt-Assertion` header. This file checks that pass. If it is
    genuine, for this application, and not expired, the person is let in
    without the Box Beacon password.

    The pass is a JWT ("JSON Web Token"): a few facts about the person, signed
    by Cloudflare. Anyone can write the header, but only Cloudflare can sign
    it, so a faked or altered pass fails the signature check and is refused.

What uses it:
    app/main.py, in the login check that runs before every page.

What it needs:
    Two settings in .env, both from the Cloudflare Zero Trust dashboard:
        CF_ACCESS_TEAM_DOMAIN  e.g. yourteam.cloudflareaccess.com
        CF_ACCESS_AUD          the application's "Application Audience (AUD) Tag"
    The PyJWT library (with its crypto extra) to check signatures, and
    internet access to fetch Cloudflare's public signing keys, which it caches.
"""

from __future__ import annotations

import os
from typing import Callable

import jwt

# The header Cloudflare Access adds to every request it lets through.
ACCESS_HEADER = "cf-access-jwt-assertion"

# Allow a few seconds of difference between Cloudflare's clock and the Pi's.
CLOCK_LEEWAY_SECONDS = 30


class CloudflareAccess:
    """Checks Cloudflare Access passes for one Access application."""

    def __init__(self, team_domain: str, audience: str, key_lookup: Callable[[str], object] | None = None):
        """Set up the checker.

        team_domain  your Cloudflare team address, with or without https://
        audience     the application's AUD tag
        key_lookup   finds the public key that signed a pass; tests swap in their own
        """
        domain = team_domain.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
        self.issuer = f"https://{domain}"
        self.audience = audience.strip()
        if key_lookup is None:
            # Downloads Cloudflare's public keys once and keeps them, fetching
            # again only when a pass is signed with a key it has not seen.
            keys = jwt.PyJWKClient(f"{self.issuer}/cdn-cgi/access/certs", cache_keys=True)
            key_lookup = lambda token: keys.get_signing_key_from_jwt(token).key  # noqa: E731
        self.key_lookup = key_lookup

    @classmethod
    def from_env(cls) -> "CloudflareAccess | None":
        """Build a checker from .env, or return None when single sign-on is not set up."""
        team = os.environ.get("CF_ACCESS_TEAM_DOMAIN", "").strip()
        audience = os.environ.get("CF_ACCESS_AUD", "").strip()
        if team and audience:
            return cls(team, audience)
        return None

    def user(self, token: str) -> str | None:
        """Return the signed-in person's email if the pass is genuine, otherwise None.

        jwt.decode does every check in one go: the signature matches Cloudflare's
        key, the pass is for this application (audience), it came from your team
        (issuer), and it has not expired.
        """
        if not token:
            return None
        try:
            claims = jwt.decode(
                token,
                self.key_lookup(token),
                algorithms=["RS256"],
                audience=self.audience,
                issuer=self.issuer,
                leeway=CLOCK_LEEWAY_SECONDS,
                options={"require": ["exp", "iat", "aud", "iss"]},
            )
        except Exception as err:  # any problem at all means "not signed in"
            print(f"[sso] pass refused: {type(err).__name__}")
            return None
        return str(claims.get("email") or claims.get("sub") or "signed in")
