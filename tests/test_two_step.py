"""
Tests for two-step sign-in (app/two_step.py), from the codes themselves to the sign-in page.

Run with: pytest tests/test_two_step.py
"""

import base64
import re
import time

import pytest

from app.two_step import EVERY, MANY_RECOVERY, MOST_WRONG, MOST_WRONG_AN_HOUR, StartAgain, TooManyCodes, TwoStep, code_at
from app.users import Users

NOW = 1_800_000_000.0


@pytest.fixture
def sam(tmp_path):
    """Sam, with two-step sign-in switched on. Gives (everyone's second steps, Sam's id, the secret, the recovery codes)."""
    users = Users(tmp_path)
    who = users.add("Sam", "", "admin", "three-random-words")["id"]
    steps = TwoStep(users)
    secret, _ = steps.start(who, "Sam", NOW)
    codes = steps.confirm(who, code_at(secret, int(NOW // EVERY)), NOW)
    return steps, who, secret, codes


def test_the_codes_match_the_standard():
    """The examples in RFC 6238, cut to six digits."""
    secret = base64.b32encode(b"12345678901234567890").decode()
    for ts, code in ((59, "287082"), (1111111109, "081804"), (1111111111, "050471"), (1234567890, "005924"), (2000000000, "279037"), (20000000000, "353130")):
        assert code_at(secret, ts // EVERY) == code


def test_a_code_works_once_and_only_near_its_time(sam):
    steps, who, secret, _ = sam
    later = NOW + 10 * EVERY
    code = code_at(secret, int(later // EVERY))
    assert not steps.check(who, code, NOW + EVERY) and not steps.check(who, code, later + 3 * EVERY)
    assert steps.check(who, f" {code[:3]} {code[3:]} ", later + EVERY) and not steps.check(who, code, later + EVERY), "someone watching can't use it again"
    assert not steps.check(who, code_at(secret, int(later // EVERY) - 1), later), "nor an older one"
    assert not steps.check(who, "", later) and not steps.check(who, "abcdef", later) and not steps.check("nobody", code, later)


def test_recovery_codes_each_work_once(sam):
    steps, who, _, codes = sam
    assert len(set(codes)) == MANY_RECOVERY and all(re.fullmatch(r"[a-z2-9]{4}-[a-z2-9]{4}", c) for c in codes)
    assert steps.check(who, codes[0].upper().replace("-", " "), NOW) and not steps.check(who, codes[0], NOW) and steps.recovery_left(who) == MANY_RECOVERY - 1
    saved = steps.users.path.read_text()
    assert not any(c in saved or c.replace("-", "") in saved for c in codes)


def test_it_survives_a_restart(sam, tmp_path):
    _, who, secret, _ = sam
    again = TwoStep(Users(tmp_path))
    assert again.on(who) and again.check(who, code_at(secret, int(NOW // EVERY) + 5), NOW + 5 * EVERY)
    assert not TwoStep(Users(tmp_path), off=True).on(who), "the way back in, from the .env file"


def test_five_wrong_codes_and_its_back_to_the_password(sam):
    steps, who, secret, _ = sam
    token = steps.ask(who, True, NOW)
    for _ in range(MOST_WRONG - 1):
        assert steps.answer(token, "000000", NOW) is None
    with pytest.raises(StartAgain):
        steps.answer(token, "000000", NOW)
    with pytest.raises(StartAgain):
        steps.answer(token, code_at(secret, int(NOW // EVERY) + 1), NOW), "even the right one, by then"
    token = steps.ask(who, True, NOW)
    with pytest.raises(StartAgain):
        steps.answer(token, code_at(secret, int(NOW // EVERY) + 20), NOW + 600), "or after ten minutes"
    token = steps.ask(who, True, NOW)
    assert steps.answer(token, code_at(secret, int(NOW // EVERY) + 1), NOW) == (who, True)
    with pytest.raises(StartAgain):
        steps.answer(token, "000000", NOW)


def test_codes_cant_be_guessed_all_day(sam):
    """Someone who has the password gets twenty tries an hour. Whoever it belongs to can still get in with a recovery code."""
    steps, who, secret, codes = sam
    for second in range(MOST_WRONG_AN_HOUR):
        assert not steps.check(who, "000000", NOW + second)
    with pytest.raises(TooManyCodes):
        steps.check(who, code_at(secret, int(NOW // EVERY) + 2), NOW + 2 * EVERY)
    assert steps.check(who, codes[0], NOW + 60) and not steps.check(who, "000000", NOW + 3700)
    assert steps.check(who, code_at(secret, int((NOW + 3700) // EVERY)), NOW + 3700)


def test_its_only_on_once_the_app_has_given_a_right_code(tmp_path):
    users = Users(tmp_path)
    who = users.add("Sam", "", "admin", "three-random-words")["id"]
    steps = TwoStep(users)
    secret, address = steps.start(who, "Sam", NOW)
    assert address.startswith("otpauth://totp/Box%20Beacon%3ASam?secret=") and secret in address
    with pytest.raises(ValueError, match="isn't right"):
        steps.confirm(who, "000000", NOW)
    assert not steps.on(who)
    with pytest.raises(ValueError, match="too long"):
        steps.confirm(who, code_at(secret, int(NOW // EVERY) + 40), NOW + 1200)
    with pytest.raises(ValueError):
        steps.confirm("nobody", "000000", NOW)


# ------------------------------------------------------------------ through the web server
PASSWORD = "correct-horse-battery"


@pytest.fixture
def browser(client):
    """A browser with nobody signed in, and the main admin's second step switched off again afterwards."""
    from fastapi.testclient import TestClient

    from app import main
    fresh = TestClient(main.app, follow_redirects=False)
    yield fresh
    main.two_step.stop("main")
    main.two_step.waiting.clear()


def sign_in(browser, password=PASSWORD):
    """Type the main admin's name and a password."""
    return browser.post("/auth/password", data={"name": "admin", "password": password, "then": "/#issues/7", "keep": "1"})


def next_code(secret, ahead=0):
    """The code an app would show now, or one or two later."""
    return code_at(secret.replace(" ", ""), int(time.time() // EVERY) + ahead)


def switch_on(browser):
    """Turn it on from the dashboard, the way a person does. Returns the secret and the recovery codes."""
    assert sign_in(browser).status_code == 303
    assert browser.post("/api/me/two-step/start", json={"password": "wrong"}).status_code == 400
    started = browser.post("/api/me/two-step/start", json={"password": PASSWORD}).json()
    assert started["code"].startswith("<svg") and browser.post("/api/me/two-step/confirm", json={"code": "123"}).status_code == 400
    return started["secret"], browser.post("/api/me/two-step/confirm", json={"code": next_code(started["secret"])}).json()["recovery"]


def test_signing_in_takes_both_steps(client, auth, browser):
    from fastapi.testclient import TestClient

    from app import main
    elsewhere = TestClient(main.app, follow_redirects=False)
    sign_in(elsewhere)
    assert elsewhere.get("/api/state").status_code == 200
    secret, codes = switch_on(browser)
    assert browser.get("/api/me/two-step").json() == {"on": True, "recovery_left": MANY_RECOVERY, "paused": False}, "the browser that did it stays signed in"
    assert elsewhere.get("/api/state").status_code == 401, "any other has to show a code"
    # The password alone gets no cookie, and a program that only has the password is refused.
    page = sign_in(elsewhere)
    assert page.status_code == 200 and "authenticator app" in page.text and "set-cookie" not in page.headers and elsewhere.get("/api/state").status_code == 401
    assert client.get("/api/state", headers=auth).status_code == 401
    token = re.search(r'name="token" value="([^"]+)"', page.text).group(1)
    wrong = elsewhere.post("/auth/code", data={"token": token, "code": "000000", "then": "/"})
    assert wrong.status_code == 401 and "set-cookie" not in wrong.headers and f'value="{token}"' in wrong.text
    right = elsewhere.post("/auth/code", data={"token": token, "code": next_code(secret, 1), "then": "/#issues/7"})
    assert right.status_code == 303 and right.headers["location"] == "/#issues/7" and "Max-Age" in right.headers["set-cookie"], "it's still kept signed in"
    assert elsewhere.get("/api/state").status_code == 200
    # Without the phone, a recovery code does.
    page = sign_in(TestClient(main.app))
    token = re.search(r'name="token" value="([^"]+)"', page.text).group(1)
    assert elsewhere.post("/auth/code", data={"token": token, "code": "", "recovery": codes[0], "then": "/"}).status_code == 303
    assert elsewhere.post("/api/me/two-step/off", json={"password": "wrong"}).status_code == 400 and main.two_step.on("main")
    assert elsewhere.post("/api/me/two-step/off", json={"password": PASSWORD}).json() == {"on": False} and client.get("/api/state", headers=auth).status_code == 200


def test_the_way_back_in_from_the_env_file(browser):
    """A main admin with no phone and no codes: the password is enough while the line is there, and they can turn it off for good."""
    from app import main
    switch_on(browser)
    main.two_step.off = True
    try:
        from fastapi.testclient import TestClient
        lost = TestClient(main.app, follow_redirects=False)
        assert sign_in(lost).status_code == 303 and lost.get("/api/me/two-step").json()["paused"] and lost.get("/api/me/two-step").json()["on"]
        lost.post("/api/me/two-step/off", json={"password": PASSWORD})
    finally:
        main.two_step.off = False
    assert not main.two_step.on("main")


def test_the_secrets_stay_put(client, auth, browser):
    """Not in Settings, the backup or the list of people, and the change log says someone had the password but not the code."""
    from app import main
    secret, codes = switch_on(browser)
    token = re.search(r'name="token" value="([^"]+)"', sign_in(browser).text).group(1)
    browser.post("/auth/code", data={"token": token, "code": "000000", "then": "/"})
    token = re.search(r'name="token" value="([^"]+)"', sign_in(browser).text).group(1)
    browser.post("/auth/code", data={"token": token, "code": next_code(secret, 1), "then": "/"})
    for path in ("/api/settings", "/api/settings/backup", "/api/users", "/api/me/two-step", "/api/settings/changes", "/api/state"):
        text = browser.get(path).text
        assert secret.replace(" ", "") not in text and codes[0] not in text and "recovery\": [" not in text, path
    assert "Had the right password, but not the code" in browser.get("/api/settings/changes").text and main.two_step.on("main")


def test_a_made_up_token_gets_nowhere(browser):
    switch_on(browser)
    for token in ("", "nonsense", "main"):
        answer = browser.post("/auth/code", data={"token": token, "code": "000000", "then": "https://evil.example"})
        assert answer.status_code == 401 and "set-cookie" not in answer.headers and "evil.example" not in answer.text
    assert browser.post("/auth/code", data={"token": "x"}, headers={"origin": "https://evil.example"}).status_code == 403


def test_an_admin_can_turn_it_off_for_someone_who_lost_their_phone(client, auth):
    from app import main
    client.post("/api/users", headers=auth, json={"name": "Pat", "role": "reader", "password": "three-random-words"})
    pat = main.users.by_password("Pat", "three-random-words")["id"]
    secret, _ = main.two_step.start(pat, "Pat")
    main.two_step.confirm(pat, next_code(secret))
    pats = {"Authorization": "Basic " + base64.b64encode(b"Pat:three-random-words").decode()}
    assert client.get("/api/state", headers=pats).status_code == 401
    assert next(p for p in client.get("/api/users", headers=auth).json()["people"] if p["name"] == "Pat")["two_step"] and "secret" not in client.get("/api/users", headers=auth).text
    assert client.request("DELETE", f"/api/users/{pat}/two-step", headers=auth).status_code == 200 and client.get("/api/state", headers=pats).status_code == 200
    assert client.request("DELETE", "/api/users/u-nobody/two-step", headers=auth).status_code == 404
    client.request("DELETE", f"/api/users/{pat}", headers=auth)
