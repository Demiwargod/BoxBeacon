"""
Tests for app/users.py and the sign-in pages - who gets in, and what each role may do.

The most important one tries every single route as every role, so a new route
can't be added that a Reader could use to change something.
"""

import base64
import json
from types import SimpleNamespace

import pytest

from app.passwords import check_password, make_hash, matches
from app.users import SavedSessions, Users, may
from tests.conftest import only_us

GOOD = "three-random-words"


def basic(name, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()}


@pytest.fixture
def people(client, auth):
    """Roles switched on, with one person of each kind. Everyone is removed again afterwards."""
    from app.main import users
    for name, role in (("Ann", "admin"), ("Pat", "power"), ("Rae", "reader")):
        reply = client.post("/api/users", headers=auth, json={"name": name, "email": f"{name.lower()}@example.com", "role": role, "password": GOOD})
        assert reply.status_code == 200, reply.text
    yield {role: basic(name, GOOD) for name, role in (("Ann", "admin"), ("Pat", "power"), ("Rae", "reader"))}
    users.people.clear()
    users.set_new_people("reader")


# ------------------------------------------------------------------ passwords
def test_passwords_are_scrambled_and_each_is_different():
    first, second = make_hash(GOOD), make_hash(GOOD)
    assert GOOD not in first and first != second
    assert matches(GOOD, first) and matches(GOOD, second) and not matches("three-random-word", first)
    assert not matches(GOOD, "") and not matches(GOOD, "rubbish") and not matches("x" * 5000, first)


@pytest.mark.parametrize("poor", ["", "short", "elevenchars", "aaaaaaaaaaaaaaa", "x" * 300])
def test_poor_passwords_are_refused(poor):
    with pytest.raises(ValueError):
        check_password(poor)


# ------------------------------------------------------------------ what each role may do, on every route
READERS_MAY = {("GET", p) for p in (
    "/", "/api/state", "/api/events", "/api/events/{event_id}", "/api/containers", "/api/issues", "/api/issues/{issue_id}", "/api/maintenance", "/api/certificates", "/api/scan", "/api/cloud/storage", "/api/cloud/costs",
    "/api/history/{device_id:path}", "/api/network/switches", "/api/network/map", "/api/network/port",
    "/api/network/connected/{device_id:path}", "/api/patches", "/api/internet", "/api/reports/week", "/api/reports/power", "/api/export/{what}", "/api/me/two-step", "/api/v1/summary", "/api/v1/devices",
    "/api/v1/devices/{device_id:path}", "/api/v1/issues", "/api/v1/switches", "/api/v1/internet",
    "/api/too-old", "/api/reports/cyber", "/api/reports/away", "/api/reports/handover", "/api/reports/stickers", "/api/reported/{device_id:path}", "/api/building")} | {("PUT", "/api/me/password"), ("POST", "/api/me/two-step/start"), ("POST", "/api/me/two-step/confirm"), ("POST", "/api/me/two-step/off"), ("POST", "/api/reported")}
POWER_MAY = READERS_MAY | {("POST", "/api/issues/{issue_id}/{what}"), ("POST", "/api/mutes"), ("DELETE", "/api/mutes/{mute_id}"),
                           ("PUT", "/api/maintenance"), ("DELETE", "/api/maintenance/{window_id}"),
                           ("POST", "/api/patches/skip"), ("POST", "/api/patches/looked"), ("POST", "/api/arrivals"), ("POST", "/api/internet/test"), ("PUT", "/api/too-old/{key:path}"), ("PUT", "/api/notes/{device_id:path}"), ("PUT", "/api/building/places"), ("PUT", "/api/building/names")}


def every_route():
    """(method, path) for every route that needs signing in."""
    from fastapi.routing import APIRoute

    from app.main import OPEN_PATHS, SIGNIN_PATHS, app

    def walk(routes):
        """Routes can be kept inside other lists of routes, so look inside those too."""
        for route in routes:
            inner = getattr(route, "original_router", None) or getattr(route, "routes", None)
            if isinstance(route, APIRoute):
                yield from ((method, route.path) for method in route.methods)
            elif inner is not None:
                yield from walk(getattr(inner, "routes", inner))
    return sorted({(m, p) for m, p in walk(app.routes) if p not in OPEN_PATHS and p not in SIGNIN_PATHS})


def test_every_route_was_found():
    routes = every_route()
    assert len(routes) > 55 and ("POST", "/api/mutes") in routes and ("PUT", "/api/settings/email") in routes


def test_nothing_works_without_signing_in(client):
    from app.assistant_sign_in import NO_LOGIN
    for method, path in every_route():  # where an AI assistant introduces itself isn't there at all on plain http
        assert client.request(method, path).status_code == (404 if path in NO_LOGIN else 401), (method, path)


def test_over_https_only_introducing_an_assistant_works_without_signing_in():
    """Anything new in this list has to be somebody's decision, and not an accident."""
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app, base_url="https://office.example", follow_redirects=False) as away:
        open_to_all = {path for method, path in every_route() if away.request(method, path).status_code != 401}
    assert open_to_all == {"/mcp/register", "/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-authorization-server",
                           "/mcp/token"}  # the last gives nothing without a code, which only an admin can have made


def test_readers_and_power_users_can_only_do_what_they_should(client, people):
    for method, path in every_route():
        real = path.replace("{issue_id}", "999999").replace("{event_id}", "999999").replace("{mute_id}", "999999").replace("{device_id:path}", "x").replace("{what}", "comment")
        for role, allowed in (("reader", READERS_MAY), ("power", POWER_MAY)):
            code = client.request(method, real, headers=people[role], json={} if method != "GET" else None).status_code
            if path.startswith(("/mcp", "/.well-known/")):  # for AI assistants: nobody's password opens these, whatever their role
                assert code == (401 if path == "/mcp" else 404), (role, path, code)
                continue
            assert (code != 403) == ((method, path) in allowed), (role, method, path, code)


def test_the_files_behind_the_page_can_be_read_by_everyone_signed_in(client, people):
    assert client.get("/static/app.js", headers=people["reader"]).status_code == 200
    assert not may("reader", "POST", "/") and not may("power", "DELETE", "/static/app.js")


# ------------------------------------------------------------------ switching roles on
def test_before_anyone_is_added_everyone_is_an_admin(tmp_path):
    users = Users(tmp_path)
    assert users.role_for_email("anyone@example.com") == "admin"
    users.add("Ann", "ann@example.com", "admin")
    assert users.role_for_email("anyone@example.com") == "reader"
    assert users.role_for_email("ANN@example.com") == "admin"
    users.set_new_people("refuse")
    assert users.role_for_email("anyone@example.com") is None


def test_whoever_switches_roles_on_through_single_sign_on_stays_an_admin(client, monkeypatch):
    from app import main

    async def owner(_request):
        return "owner@example.com"

    monkeypatch.setattr(main, "sso_user", owner)
    try:
        reply = client.post("/api/users", json={"name": "Jo", "email": "jo@example.com", "role": "reader"})
        assert {(p["email"], p["role"]) for p in reply.json()["people"]} == {("jo@example.com", "reader"), ("owner@example.com", "admin")}
        assert client.get("/api/settings").status_code == 200
        # Set to refuse strangers, someone let in by Cloudflare who isn't listed sees a page saying why.
        client.put("/api/users/new", json={"what": "refuse"})

        async def stranger(_request):
            return "stranger@example.com"

        monkeypatch.setattr(main, "sso_user", stranger)
        page = client.get("/")
        assert page.status_code == 403 and "stranger@example.com" in page.text
        assert client.get("/api/state").status_code == 403
    finally:
        main.users.people.clear()
        main.users.set_new_people("reader")


def test_the_last_admin_cant_be_removed_or_demoted(client, people, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "UI_PASS", "")  # no name and password in .env, so the list is all there is
    ann = next(p for p in main.users.view() if p["name"] == "Ann")
    assert client.put(f"/api/users/{ann['id']}", headers=people["admin"], json={"name": "Ann", "email": "ann@example.com", "role": "reader"}).status_code == 400
    assert client.delete(f"/api/users/{ann['id']}", headers=people["admin"]).status_code == 400


# ------------------------------------------------------------------ the list
def test_passwords_never_leave(client, auth, people):
    from app.main import users
    shown = client.get("/api/users", headers=auth).text
    assert "scrypt" not in shown and GOOD not in shown
    kept = users.path.read_text()
    assert GOOD not in kept and "scrypt" in kept and only_us(users.path)


@pytest.mark.parametrize("details", [
    {"name": "", "role": "reader", "password": GOOD}, {"name": "Pat", "role": "reader", "password": GOOD},
    {"name": "admin", "role": "reader", "password": GOOD}, {"name": "New", "role": "boss", "password": GOOD},
    {"name": "New", "role": "reader"}, {"name": "New", "role": "reader", "password": "short"},
    {"name": "New", "email": "pat@example.com", "role": "reader"}, {"name": "New", "email": "nonsense", "role": "reader"},
    {"name": "a:b", "role": "reader", "password": GOOD}])
def test_mistakes_are_explained(client, auth, people, details):
    reply = client.post("/api/users", headers=auth, json=details)
    assert reply.status_code == 400 and len(reply.json()["detail"]) > 10


def test_changing_someone_takes_effect_at_once(client, auth, people):
    from app.main import users
    pat = next(p for p in users.view() if p["name"] == "Pat")
    client.put(f"/api/users/{pat['id']}", headers=auth, json={"name": "Pat", "email": "", "role": "reader"})
    assert client.post("/api/mutes", headers=people["power"], json={"kind": "all", "hours": 1}).status_code == 403
    client.delete(f"/api/users/{pat['id']}", headers=auth)
    assert client.get("/api/state", headers=people["power"]).status_code == 401


# ------------------------------------------------------------------ the sign-in page and its cookie
def sign_in(client, name, password, **more):
    return client.post("/auth/password", data={"name": name, "password": password, **more}, follow_redirects=False)


@pytest.fixture
def browser(client):
    """The shared test browser with no cookies, before and after."""
    client.cookies.clear()
    yield client
    client.cookies.clear()


def test_a_page_leads_to_the_sign_in_form_and_back(browser, people):
    asked = browser.get("/", headers={"accept": "text/html"}, follow_redirects=False)
    assert asked.status_code == 303 and asked.headers["location"].startswith("/auth/signin")
    assert 'action="/auth/password"' in browser.get("/auth/signin").text
    done = sign_in(browser, "pat", GOOD, then="/#issues/5")
    assert done.status_code == 303 and done.headers["location"] == "/#issues/5"
    cookie = done.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Max-Age=43200" in cookie
    assert browser.get("/api/state").json()["user"]["role"] == "power"
    browser.get("/auth/signout")
    assert browser.get("/api/state").status_code == 401


def test_the_main_admin_signs_in_the_same_way(browser):
    assert sign_in(browser, "admin", "correct-horse-battery", keep="1").headers["set-cookie"].count("Max-Age=2592000") == 1
    assert browser.get("/api/settings").status_code == 200


@pytest.mark.parametrize("elsewhere", ["https://evil.example/", "//evil.example", "/\\evil.example", "/\t/evil.example", "/auth/signout", "javascript:alert(1)"])
def test_signing_in_never_sends_you_to_another_site(browser, people, elsewhere):
    assert sign_in(browser, "Pat", GOOD, then=elsewhere).headers["location"] == "/"


def test_a_wrong_password_waits_longer_each_time(browser, people, monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    # Only what the sign-in calls asyncio. Everything shares the real one, and a background job that woke up
    # just then would find it never has to wait, and go round for ever without letting anything else run.
    monkeypatch.setattr("app.users.asyncio", SimpleNamespace(sleep=sleep))
    for _ in range(3):
        wrong = sign_in(browser, "Pat", "not-this-one<b>")
        assert wrong.status_code == 401 and "don't match" in wrong.text.replace("&#x27;", "'") and "<b>" not in wrong.text
    assert waits == sorted(waits) and waits[2] > waits[0]
    assert sign_in(browser, "Pat", GOOD).status_code == 303  # never locked out


def test_another_site_cant_press_buttons_with_your_cookie(browser, people):
    sign_in(browser, "Ann", GOOD)
    mute = {"kind": "all", "hours": 1}
    assert browser.post("/api/mutes", json=mute, headers={"origin": "https://evil.example"}).status_code == 403
    assert browser.post("/api/mutes", json=mute, headers={"origin": "http://testserver"}).status_code == 200
    from app.main import issues
    issues.unmute(issues.mutes()[0]["id"], "test")


@pytest.mark.parametrize("headers, code", [
    ({"origin": "http://testserver"}, 303), ({"origin": "https://evil.example"}, 403), ({"origin": "null"}, 403),
    ({"sec-fetch-site": "same-origin", "origin": "https://console.example.com"}, 303),  # a tunnel that changes the Host header
    ({"origin": "https://console.example.com", "x-forwarded-host": "console.example.com"}, 303),
    ({"sec-fetch-site": "cross-site", "origin": "http://testserver"}, 403), ({"sec-fetch-site": "same-site"}, 403)])
def test_where_the_sign_in_form_may_come_from(browser, people, headers, code):
    done = browser.post("/auth/password", data={"name": "Pat", "password": GOOD}, headers=headers, follow_redirects=False)
    assert done.status_code == code


def test_the_sign_in_page_lets_the_browser_say_where_the_form_came_from(browser):
    # With "no-referrer", browsers send "Origin: null" and nobody could sign in.
    assert browser.get("/auth/signin").headers["referrer-policy"] == "same-origin"


def test_a_new_password_signs_out_everywhere_else(browser, people, auth):
    sign_in(browser, "Pat", GOOD)
    mine = dict(browser.cookies)
    browser.cookies.clear()
    sign_in(browser, "Pat", GOOD)
    assert browser.put("/api/me/password", json={"old": "wrong", "new": "four-other-random-words"}).status_code == 400
    assert browser.put("/api/me/password", json={"old": GOOD, "new": "four-other-random-words"}).status_code == 200
    assert browser.get("/api/state").status_code == 200
    browser.cookies.clear()
    browser.cookies.update(mine)
    assert browser.get("/api/state").status_code == 401


def test_sessions_survive_a_restart_but_the_file_cant_sign_you_in(tmp_path):
    saved = SavedSessions(tmp_path)
    cookie, _ = saved.open("u-1", keep=False)
    assert SavedSessions(tmp_path).who(cookie) == "u-1"
    kept = json.loads((tmp_path / "sessions.json").read_text())
    assert cookie not in kept and saved.who(next(iter(kept))) is None
    assert saved.who(cookie, now=4_000_000_000) is None
