"""
Tests for app/sso.py and single sign-on in app/main.py.

The tests play the part of Cloudflare: they make their own signing key, sign
passes with it, and tell Box Beacon to trust that key. No internet is used.
The checks that matter most are the refusals: a pass that is forged, expired
or meant for another application must never get in.

What it needs: the PyJWT and cryptography libraries (in requirements.txt).
"""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.sso import CloudflareAccess

TEAM = "example.cloudflareaccess.com"
AUD = "test-application-aud-tag"

# Our stand-in for Cloudflare's signing key, and a second key nobody trusts.
CLOUDFLARE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
STRANGER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_pass(key=CLOUDFLARE_KEY, audience=AUD, issuer=f"https://{TEAM}", expires_in=300, email="owner@example.com"):
    """Sign a pass the way Cloudflare Access does, with any details changed for a test."""
    now = int(time.time())
    claims = {"aud": [audience], "iss": issuer, "iat": now, "exp": now + expires_in, "email": email, "sub": "user-1"}
    return jwt.encode(claims, key, algorithm="RS256")


@pytest.fixture
def checker():
    """A checker that trusts our stand-in Cloudflare key."""
    return CloudflareAccess(TEAM, AUD, key_lookup=lambda token: CLOUDFLARE_KEY.public_key())


# ------------------------------------------------------------------ the checker on its own
def test_genuine_pass_gives_the_email(checker):
    assert checker.user(make_pass()) == "owner@example.com"


def test_team_address_can_include_https():
    checker = CloudflareAccess(f"https://{TEAM}/", AUD, key_lookup=lambda token: CLOUDFLARE_KEY.public_key())
    assert checker.user(make_pass()) == "owner@example.com"


@pytest.mark.parametrize(
    "bad_pass",
    [
        make_pass(key=STRANGER_KEY),  # forged: signed by someone else
        make_pass(audience="another-application"),  # for a different Access application
        make_pass(issuer="https://someone-else.cloudflareaccess.com"),  # from a different team
        make_pass(expires_in=-600),  # expired ten minutes ago
        "not-a-pass-at-all",
        "",
    ],
)
def test_bad_passes_are_refused(checker, bad_pass):
    assert checker.user(bad_pass) is None


def test_off_unless_both_settings_are_present(monkeypatch):
    monkeypatch.setenv("CF_ACCESS_TEAM_DOMAIN", TEAM)
    monkeypatch.delenv("CF_ACCESS_AUD", raising=False)
    assert CloudflareAccess.from_env() is None


# ------------------------------------------------------------------ the dashboard with single sign-on
def test_genuine_pass_opens_dashboard_without_password(client, checker, monkeypatch):
    monkeypatch.setattr("app.main.SSO", checker)
    response = client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": make_pass()})
    assert response.status_code == 200


def test_forged_pass_still_needs_password(client, checker, monkeypatch):
    monkeypatch.setattr("app.main.SSO", checker)
    response = client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": make_pass(key=STRANGER_KEY)})
    assert response.status_code == 401


def test_password_still_works_alongside_sso(client, checker, auth, monkeypatch):
    monkeypatch.setattr("app.main.SSO", checker)
    assert client.get("/api/state", headers=auth).status_code == 200


def test_pass_is_ignored_when_sso_is_off(client, monkeypatch):
    monkeypatch.setattr("app.main.SSO", None)
    response = client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": make_pass()})
    assert response.status_code == 401


def test_sso_only_shows_cloudflare_page_without_a_pass(client, checker, monkeypatch):
    monkeypatch.setattr("app.main.SSO", checker)
    monkeypatch.setattr("app.main.UI_PASS", "")
    response = client.get("/")
    assert response.status_code == 401
    assert "Sign in through Cloudflare" in response.text
    assert client.get("/", headers={"Cf-Access-Jwt-Assertion": make_pass()}).status_code == 200


def test_dashboard_shows_who_signed_in_and_how(client, checker, auth, monkeypatch):
    monkeypatch.setattr("app.main.SSO", checker)
    through_cloudflare = client.get("/api/state", headers={"Cf-Access-Jwt-Assertion": make_pass()}).json()["user"]
    assert through_cloudflare["name"] == "owner@example.com" and through_cloudflare["via"] == "Cloudflare"
    with_password = client.get("/api/state", headers=auth).json()["user"]
    assert with_password["via"] == "password"
