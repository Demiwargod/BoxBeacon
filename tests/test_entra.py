"""
Tests for signing in with Microsoft Entra on site (app/entra.py), the local
HTTPS address (app/local_tls.py) and their Settings (app/main.py).

Microsoft is never contacted: a stand-in answers the token request and signs
its passes with a test key, so every check (signature, app, organisation,
expiry, nonce, PKCE) is tried for real, including the ways it must fail.
"""

import base64
import hashlib
import ssl
import time
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.entra import (COOKIE, STARTED_COOKIE, EntraSignIn, Sessions, SignInRefused, check_allowed, is_allowed)

TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
BROWSER = "the cookie of the browser that started it"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeMicrosoft:
    """Answers Box Beacon's token request the way Microsoft does, with a pass signed by KEY."""

    def __init__(self, email="sam@example.com", tenant=TENANT, audience=CLIENT, nonce=None, expires_in=3600,
                 error=None):
        self.email, self.tenant, self.audience, self.nonce = email, tenant, audience, nonce
        self.expires_in, self.error = expires_in, error
        self.challenge = ""  # set by the test from the address Box Beacon built
        self.seen: dict = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.seen = form
        if self.error:
            return httpx.Response(400, json={"error": "invalid_client", "error_description": self.error})
        # PKCE: the secret Box Beacon kept must match the challenge it sent first.
        proof = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
        if proof != self.challenge or form.get("code") != "good-code":
            return httpx.Response(400, json={"error": "invalid_grant", "error_description": "AADSTS54005: bad code"})
        now = int(time.time())
        claims = {"aud": self.audience, "iss": f"https://login.microsoftonline.com/{self.tenant}/v2.0",
                  "iat": now, "nbf": now, "exp": now + self.expires_in, "tid": self.tenant,
                  "nonce": self.nonce or self.expected_nonce, "preferred_username": self.email, "name": "Sam"}
        return httpx.Response(200, json={"id_token": jwt.encode(claims, KEY, algorithm="RS256")})


def make_signin(fake: FakeMicrosoft, allowed=None) -> EntraSignIn:
    """An EntraSignIn that talks to the stand-in instead of Microsoft."""
    return EntraSignIn(TENANT, CLIENT, "s3cret", allowed or [],
                       http=httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)),
                       key_lookup=lambda token: KEY.public_key())


def begin(signin: EntraSignIn, fake: FakeMicrosoft, then="/") -> str:
    """Start a sign-in and note what Box Beacon sent to Microsoft; returns the state."""
    query = parse_qs(urlparse(signin.start("https://192.168.1.50:8444/auth/entra/callback", then, BROWSER)).query)
    assert query["code_challenge_method"] == ["S256"] and query["client_id"] == [CLIENT]
    fake.challenge, fake.expected_nonce = query["code_challenge"][0], query["nonce"][0]
    return query["state"][0]


# ------------------------------------------------------------------ who may sign in
def test_allowed_list_takes_emails_and_domains():
    assert check_allowed("Sam@Example.com, @partner.co.uk\n\n") == ["sam@example.com", "@partner.co.uk"]
    assert check_allowed("") == []
    with pytest.raises(ValueError, match="not an email address or a domain"):
        check_allowed("sam")
    assert is_allowed("anyone@example.com", [])
    assert is_allowed("jo@partner.co.uk", ["@partner.co.uk"])
    assert not is_allowed("jo@evil.com", ["sam@example.com", "@partner.co.uk"])


# ------------------------------------------------------------------ the sign-in itself
@pytest.mark.anyio
async def test_a_good_sign_in_gives_the_email_and_the_page_to_return_to():
    fake = FakeMicrosoft()
    signin = make_signin(fake)
    state = begin(signin, fake, then="/#hardware")
    assert await signin.finish("good-code", state, BROWSER) == ("sam@example.com", "/#hardware")
    assert fake.seen["client_secret"] == "s3cret" and fake.seen["grant_type"] == "authorization_code"
    with pytest.raises(SignInRefused, match="expired or wasn't started here"):
        await signin.finish("good-code", state, BROWSER)  # each sign-in works once


@pytest.mark.anyio
@pytest.mark.parametrize("fake, reason", [
    (FakeMicrosoft(tenant="99999999-2222-3333-4444-555555555555"), "didn't check out"),  # another organisation
    (FakeMicrosoft(audience="99999999-bbbb-cccc-dddd-eeeeeeeeeeee"), "didn't check out"),  # made for another app
    (FakeMicrosoft(expires_in=-600), "didn't check out"),  # ran out
    (FakeMicrosoft(nonce="someone-elses-sign-in"), "wasn't for this sign-in"),
    (FakeMicrosoft(error="AADSTS7000215: Invalid client secret provided."), "client secret is wrong"),
])
async def test_bad_passes_are_refused(fake, reason):
    signin = make_signin(fake)
    with pytest.raises(SignInRefused, match=reason):
        await signin.finish("good-code", begin(signin, fake), BROWSER)


@pytest.mark.anyio
async def test_a_stolen_code_or_unknown_sign_in_is_refused():
    fake = FakeMicrosoft()
    signin = make_signin(fake)
    begin(signin, fake)
    with pytest.raises(SignInRefused, match="expired or wasn't started here"):
        await signin.finish("good-code", "a-state-we-never-made", BROWSER)
    with pytest.raises(SignInRefused, match="refused the sign-in"):
        await signin.finish("stolen-code", begin(signin, fake), BROWSER)


@pytest.mark.anyio
async def test_people_not_on_the_list_are_refused():
    fake = FakeMicrosoft(email="jo@elsewhere.com")
    signin = make_signin(fake, allowed=["@example.com"])
    with pytest.raises(SignInRefused, match="isn't on this Box Beacon's list"):
        await signin.finish("good-code", begin(signin, fake), BROWSER)


def test_never_sent_to_another_site_after_signing_in():
    signin = make_signin(FakeMicrosoft())
    for then in ("//evil.example/", "https://evil.example/"):
        signin.start("https://x/auth/entra/callback", then, BROWSER)
        assert list(signin.pending.values())[-1].then == "/"


def test_sessions_last_twelve_hours_and_can_be_ended():
    sessions = Sessions()
    value = sessions.open("sam@example.com", now=1000)
    assert sessions.who(value, now=1000 + 11 * 3600) == "sam@example.com"
    assert sessions.who(value, now=1000 + 13 * 3600) is None
    value = sessions.open("sam@example.com")
    sessions.close(value)
    assert sessions.who(value) is None and sessions.who("made-up") is None


# ------------------------------------------------------------------ Settings → Sign-in on site
def test_signin_settings_need_the_login(client):
    for method, url in (("GET", "/api/signin"), ("PUT", "/api/signin/https"), ("PUT", "/api/signin/entra"),
                        ("DELETE", "/api/signin/entra"), ("GET", "/api/signin/certificate")):
        assert client.request(method, url).status_code == 401, url


def test_entra_needs_https_and_good_ids_and_never_shows_the_secret(client, auth):
    good = {"enabled": True, "tenant": TENANT, "client_id": CLIENT, "secret": "very-secret-value"}
    answer = client.put("/api/signin/entra", json=good, headers=auth)
    assert answer.status_code == 400 and "HTTPS address first" in answer.json()["detail"]
    assert "tenant ID looks like" in client.put("/api/signin/entra", json={**good, "tenant": "contoso"},
                                                headers=auth).json()["detail"]
    client.put("/api/signin/https", json={"enabled": True, "addresses": "127.0.0.1"}, headers=auth)
    view = client.put("/api/signin/entra", json=good, headers=auth).json()
    assert view["entra"]["ready"] and view["entra"]["secret_set"]
    assert "very-secret-value" not in str(view)
    # An empty secret box keeps the saved secret.
    view = client.put("/api/signin/entra", json={**good, "secret": ""}, headers=auth).json()
    assert view["entra"]["secret_set"]
    backup = client.get("/api/settings/backup", headers=auth).text
    assert "## Sign-in on site" in backup and TENANT in backup and "very-secret-value" not in backup
    client.delete("/api/signin/entra", headers=auth)
    client.put("/api/signin/https", json={"enabled": False}, headers=auth)


def test_https_port_opens_with_a_certificate_devices_can_trust(client, auth):
    from tests.conftest import HTTPS_PORT

    view = client.put("/api/signin/https", json={"enabled": True, "addresses": "127.0.0.1\nboxbeacon.local"},
                      headers=auth).json()
    try:
        assert view["https"]["running"] and view["https"]["links"][0] == f"https://127.0.0.1:{HTTPS_PORT}/"
        assert view["entra"]["redirects"][1] == f"https://boxbeacon.local:{HTTPS_PORT}/auth/entra/callback"
        ca = client.get("/api/signin/certificate", headers=auth)
        assert ca.headers["content-disposition"].endswith('"BoxBeacon-local-CA.crt"')
        trust = ssl.create_default_context(cadata=ca.text)
        answer = httpx.get(f"https://127.0.0.1:{HTTPS_PORT}/healthz", verify=trust)
        assert answer.status_code == 200
        assert assert_refused_without_trust(HTTPS_PORT)
    finally:
        client.put("/api/signin/https", json={"enabled": False}, headers=auth)
    with pytest.raises(httpx.ConnectError):  # switched off: the port is closed
        httpx.get(f"https://127.0.0.1:{HTTPS_PORT}/healthz", verify=False)


def assert_refused_without_trust(port: int) -> bool:
    """A device that hasn't installed the certificate is warned (the connection isn't trusted)."""
    with pytest.raises(httpx.ConnectError):
        httpx.get(f"https://127.0.0.1:{port}/healthz")
    return True


# ------------------------------------------------------------------ signing in through the pages
@pytest.fixture
def secure_browser(client, auth):
    """A browser on the local HTTPS address with Microsoft sign-in on, talking to the stand-in Microsoft."""
    import app.main as main

    client.put("/api/signin/https", json={"enabled": True, "addresses": "127.0.0.1"}, headers=auth)
    fake = FakeMicrosoft()
    saved = main.entra
    main.entra = make_signin(fake)
    try:
        yield TestClient(main.app, base_url="https://127.0.0.1:8444"), fake
    finally:
        main.entra = saved
        main.sessions.close_all()
        client.put("/api/signin/https", json={"enabled": False}, headers=auth)


def test_signing_in_with_microsoft_end_to_end(secure_browser):
    browser, fake = secure_browser
    # Not signed in: pages go to the sign-in page, data asks for a reload.
    first = browser.get("/", follow_redirects=False)
    assert first.status_code == 303 and first.headers["location"].startswith("/auth/signin")
    assert browser.get("/api/state").status_code == 401
    page = browser.get("/auth/signin")
    assert "Sign in with Microsoft" in page.text and "or use a password" in page.text
    # Off to Microsoft, with the return address on this HTTPS address.
    off = browser.get("/auth/entra/start?then=/%23software", follow_redirects=False)
    sent = parse_qs(urlparse(off.headers["location"]).query)
    assert sent["redirect_uri"] == ["https://127.0.0.1:8444/auth/entra/callback"]
    fake.challenge, fake.expected_nonce = sent["code_challenge"][0], sent["nonce"][0]
    back = browser.get(f"/auth/entra/callback?code=good-code&state={sent['state'][0]}", follow_redirects=False)
    assert back.status_code == 303 and back.headers["location"] == "/#software"
    cookie = back.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie
    state = browser.get("/api/state").json()
    assert state["user"]["name"] == "sam@example.com" and state["user"]["via"] == "Microsoft"
    # A change sent from another site is refused even with the cookie.
    assert browser.put("/api/wall", json={"enabled": False}, headers={"Origin": "https://evil.example"}).status_code == 403
    # Signing out ends the session.
    assert "Signed out" in browser.get("/auth/signout").text
    assert browser.get("/api/state").status_code == 401


def test_a_sign_in_only_counts_in_the_browser_that_started_it(secure_browser):
    """Someone who may sign in could start one, stop halfway, and send the rest to somebody else as a link."""
    import app.main as main

    browser, fake = secure_browser

    def start() -> str:
        """Begin in this browser. Returns the address Microsoft sends it back to."""
        sent = parse_qs(urlparse(browser.get("/auth/entra/start?then=/%23map", follow_redirects=False).headers["location"]).query)
        fake.challenge, fake.expected_nonce = sent["code_challenge"][0], sent["nonce"][0]
        return f"/auth/entra/callback?code=good-code&state={sent['state'][0]}"

    somebody_else = TestClient(main.app, base_url="https://127.0.0.1:8444")
    refused = somebody_else.get(start())
    assert refused.status_code == 401 and "had expired or" in refused.text and somebody_else.get("/api/state").status_code == 401
    somebody_else.cookies.set(STARTED_COOKIE, "a guess", path="/auth/")
    assert somebody_else.get(start()).status_code == 401
    # Two tabs signing in at once: the first still works after the second has started.
    first = start()
    challenge = fake.challenge, fake.expected_nonce
    start()
    fake.challenge, fake.expected_nonce = challenge
    assert browser.get(first, follow_redirects=False).headers["location"] == "/#map"


def test_microsoft_errors_show_what_to_do(secure_browser):
    browser, _ = secure_browser
    page = browser.get("/auth/entra/callback?error=access_denied&error_description=AADSTS50105:+not+assigned")
    assert page.status_code == 401 and "assign you to the Box Beacon app" in page.text
    assert "This sign-in had expired" in browser.get("/auth/entra/callback?code=x&state=nope").text


def test_session_cookie_is_ignored_on_the_plain_address(secure_browser):
    import app.main as main

    plain = TestClient(main.app)  # http://testserver
    plain.cookies.set(COOKIE, main.sessions.open("sam@example.com"))
    assert plain.get("/api/state").status_code == 401  # http: password only


def test_password_still_works_on_the_https_address(secure_browser, auth):
    browser, _ = secure_browser
    assert browser.get("/api/state", headers=auth).json()["user"]["via"] == "password"
    # The address earlier versions used still leads to the sign-in page, and on to where you were going.
    assert browser.get("/password-signin?then=/%23network", follow_redirects=False).headers["location"] == "/auth/signin?then=%2F%23network"
    done = browser.post("/auth/password", data={"name": "admin", "password": "correct-horse-battery", "then": "/#network"}, follow_redirects=False)
    assert done.status_code == 303 and done.headers["location"] == "/#network"
    assert "Secure" in done.headers["set-cookie"] and "HttpOnly" in done.headers["set-cookie"]
