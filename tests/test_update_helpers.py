"""
Tests for the machines that let Box Beacon update them (app/update_helpers.py),
the reasons for a failure (app/update_reasons.py) and the addresses behind the
Update controller's pages (app/api_update_controller.py).

The certificates are real ones, and so is the encrypted connection they're
shown on.

What uses it: pytest.
"""

import hashlib
import re
import ssl
import time

import pytest

from app.secure_agents import AgentError, SecureAgents
from app.update_helpers import TakenBack, UpdateHelpers
from app.update_reasons import why
from tests.conftest import AGENT_PORT, TOKEN_HEADER
from tests.test_secure_agents import pc_connection, pc_key_and_request, write_pc_files
from tests.test_two_step import browser as somebodys_browser
from tests.test_two_step import next_code, switch_on

DER = ssl.PEM_cert_to_DER_cert
browser = somebodys_browser   # a fixture
SSL = {"name": "openssl", "new": "3.5.4", "now": "3.5.1", "security": True}


@pytest.fixture
def helpers(tmp_path):
    """Nobody has said yes yet."""
    secure = SecureAgents(tmp_path)
    secure.set_up()
    secure.set_address("192.168.1.20")
    return UpdateHelpers(secure)


# ------------------------------------------------------------------ saying yes
def test_a_code_works_once_and_only_for_an_hour(helpers):
    code = helpers.ask("agent:sign", "Sign", "linux", now=1000)
    with pytest.raises(AgentError):
        helpers.find_waiting(code, now=1000 + 3601)
    code = helpers.ask("agent:sign", "Sign", "linux")
    assert helpers.allowed() == set(), "asking isn't the same as saying yes"
    joined = helpers.join(code, pc_key_and_request()[1])
    assert joined["name"] == "Sign" and joined["report_url"].startswith("https://192.168.1.20:") and helpers.allowed() == {"agent:sign"}
    with pytest.raises(AgentError):
        helpers.join(code, pc_key_and_request()[1])
    with pytest.raises(AgentError, match="already said yes"):
        helpers.ask("agent:sign", "Sign", "linux")


def test_a_second_line_stops_the_first(helpers):
    first, second = helpers.ask("agent:sign", "Sign", "linux"), helpers.ask("agent:sign", "Sign", "linux")
    with pytest.raises(AgentError):
        helpers.find_waiting(first)
    assert helpers.find_waiting(second)["device"] == "agent:sign"


def test_guessing_codes_is_stopped(helpers):
    code = helpers.ask("agent:sign", "Sign", "linux")
    for guess in range(40):
        with pytest.raises(AgentError):
            helpers.find_waiting(f"{guess:03d}-000-000")
    with pytest.raises(AgentError) as stopped:   # even the right one, for a while
        helpers.find_waiting(code)
    assert stopped.value.status == 429


def test_a_certificate_opens_only_its_own_machine(helpers):
    one = helpers.join(helpers.ask("agent:sign", "Sign", "linux"), pc_key_and_request()[1])
    two = helpers.join(helpers.ask("agent:till", "Till", "linux"), pc_key_and_request()[1])
    assert helpers.who_is(DER(one["certificate"]))["device"] == "agent:sign" and helpers.who_is(DER(two["certificate"]))["device"] == "agent:till"
    with pytest.raises(AgentError):
        helpers.who_is(None)
    with pytest.raises(AgentError):   # an agent's certificate is for readings, and not for this
        _, code = helpers.secure.add_pc("Office PC")
        helpers.who_is(DER(helpers.secure.enrol(code, pc_key_and_request()[1])["certificate"]))
    with pytest.raises(AgentError):   # and a helper's is no good for readings
        helpers.secure.who_is(DER(one["certificate"]))


def test_one_that_is_taken_back_is_told_so(helpers):
    joined = helpers.join(helpers.ask("agent:sign", "Sign", "linux"), pc_key_and_request()[1])
    helpers.take_back("agent:sign")
    assert helpers.allowed() == set()
    with pytest.raises(TakenBack) as told:
        helpers.who_is(DER(joined["certificate"]))
    assert told.value.status == 410
    assert TakenBack is type(told.value) and UpdateHelpers(helpers.secure).kept["gone"], "it's remembered after a restart"


def test_a_renewed_certificate_replaces_the_old_one(helpers):
    joined = helpers.join(helpers.ask("agent:sign", "Sign", "linux"), pc_key_and_request()[1])
    helper = helpers.who_is(DER(joined["certificate"]))
    new = helpers.renew(helper, pc_key_and_request()[1])
    assert helpers.who_is(DER(joined["certificate"])), "the old one works until the new one is used"
    assert helpers.who_is(DER(new))
    with pytest.raises(AgentError):
        helpers.who_is(DER(joined["certificate"]))


def test_starting_the_key_again_forgets_them_all(helpers):
    helpers.join(helpers.ask("agent:sign", "Sign", "linux"), pc_key_and_request()[1])
    helpers.secure.start_over()
    assert helpers.allowed() == set()


def test_the_line_for_a_windows_pc_checks_the_program_before_it_runs(helpers):
    code = helpers.ask("pc:pc-1", "Till PC", "windows")
    line = helpers.line(code, "windows")
    sent = hashlib.sha256(helpers.program("windows").encode()).hexdigest()
    assert line.index("iwr ") < line.index(f"if ((Get-FileHash $f).Hash -eq '{sent}')") < line.index("powershell -ExecutionPolicy")
    assert "/api/enrol/updates/windows" in line and code in line and '"$env:TEMP\\boxbeacon-updates.ps1"' in line
    with pytest.raises(AgentError):
        helpers.ask("pc:mac", "Mac", "mac")


# ------------------------------------------------------------------ why it failed
def failed(text="", bad=True, code=100, **checks):
    """What a machine that failed sent back."""
    return {"code": code, "checks": {"in": {"ok": False, "why": "1 of 1 didn't go in"}, **checks}, "log": [{"text": text, "bad": bad}] if text else [], "whole": ""}


@pytest.mark.parametrize("line, problem", [
    ("E: You don't have enough free space in /var/cache/apt/archives/.", "it ran out of space"),
    ("cannot copy extracted data for './boot/firmware/kernel8.img': failed to write (No space left on device)", "the part of the disk it starts from is full"),
    ("E: Failed to fetch http://deb.example.org/x.deb  Hash Sum mismatch", "a download didn't arrive whole"),
    ("Err:1 http://deb.example.org Temporary failure resolving 'deb.example.org'", "it couldn't reach the place its updates come from"),
    ("dpkg: error processing package till (--configure):", "till stopped while it was being set up"),
    ("W: GPG error: NO_PUBKEY 0123456789", "it doesn't trust one of the places its updates come from"),
])
def test_a_reason_apt_gives_is_put_in_plain_words(line, problem):
    said = why("linux", failed(line))
    assert said["problem"] == problem and said["known"] and said["fix"] and said["code"] in line


def test_windows_codes_are_looked_up_and_one_it_does_not_know_is_not_guessed():
    assert why("windows", failed(code="0x80070070"))["problem"] == "it ran out of space"
    said = why("windows", failed("Installation Failure: error 0x8DEADBEE", code=""))
    assert not said["known"] and said["code"] == "0x8deadbee" and "doesn't know" in said["problem"]
    assert not why("linux", failed("something nobody has seen"))["known"]


def test_a_failure_afterwards_says_which_check():
    fine = {"ok": True, "why": ""}
    assert "something stopped working" in why("linux", {"checks": {"in": fine, "back": fine, "well": {"ok": False, "why": "A service isn't running: till"}}})["problem"]
    assert "can't be reached" in why("linux", {"checks": {"in": fine, "back": fine, "well": fine, "seen": {"ok": False, "why": "The till page"}}})["problem"]
    assert why("linux", {"checks": {}, "silent": True})["problem"] == "it hasn't been heard from since"


# ------------------------------------------------------------------ the addresses, with a real machine on the other end
@pytest.fixture
def sign(client, auth, tmp_path):
    """A Pi that has said yes, over the real encrypted port. Gives a way to speak as it."""
    from app import main

    client.post("/api/agent/report", headers=TOKEN_HEADER, json={"id": "sign", "name": "Sign", "type": "pi", "os": "Raspberry Pi OS 13", "metrics": {}, "disks": [], "updates": {"by": "apt", "count": 1, "security": 1, "names": [SSL], "looked": time.time()}})
    if not main.secure.is_set_up:
        assert client.post("/api/agents/setup", headers=auth).json()["listener"]["running"]
    client.put("/api/agents/address", headers=auth, json={"address": "127.0.0.1:8090"})
    made = client.post("/api/updates-plan/machines/agent:sign/allow", headers=auth)
    assert made.status_code == 200, made.text
    code = re.search(r"--code (\S+)", made.json()["line"])[1]
    script = client.get("/api/enrol/updates/linux", headers={"X-Enrol-Code": code})
    assert script.status_code == 200 and "Box Beacon's update helper" in script.text
    key, csr = pc_key_and_request()
    joined = client.post("/api/enrol/updates", json={"code": code, "csr": csr}).json()
    with pc_connection(joined["ca_certificate"], write_pc_files(tmp_path, key, joined["certificate"])) as line:
        yield lambda where="", **said: line.post(f"https://127.0.0.1:{AGENT_PORT}/v1/updates{where}", json={"stage": "idle", "looked": time.time(), "waiting": [SSL], "zone": "Europe/London", **said})
    client.delete("/api/updates-plan/machines/agent:sign/allow", headers=auth)
    client.delete("/api/devices/agent:sign", headers=auth)
    main.settings.values["update_plan"] = {}
    main.settings.save()


def test_a_machine_says_yes_and_shows_up_with_a_date(client, auth, sign):
    assert sign().status_code == 200
    shown = client.get("/api/updates-plan", headers=auth).json()
    row = next(m for m in shown["report"] if m["id"] == "agent:sign")
    assert row["allowed"] and row["state"] in ("planned", "late") and row["missing"][0]["name"] == "openssl" and row["goes"]["day"]
    assert shown["next"]["group"] and [u["name"] for u in shown["updates"]] == ["openssl"] and shown["updates"][0]["machines"] == ["Sign"]


def test_nonsense_from_a_machine_does_no_harm(client, auth, sign):
    for said in ({"waiting": "lots"}, {"waiting": [None, 5, {"name": 7}, {"name": "x" * 9999, "new": []}]}, {"result": "done"}, {"result": {"turn": ["?"], "checks": 5}}, {"result": {"turn": "t", "checks": {"in": {"items": 5.5}, "well": {"compare": True}}, "log": 3}}, {"person": "somebody"}, {"person": {"there": 5, "said": ["start"]}}, {"update_problem": 7}, {"stage": {}, "looked": "soon"}, {"zone": "../../etc/passwd"}):
        assert sign(**said).status_code == 200, said
    assert client.get("/api/updates-plan", headers=auth).status_code == 200


def test_taking_it_back_tells_the_machine(client, auth, sign):
    assert client.delete("/api/updates-plan/machines/agent:sign/allow", headers=auth).status_code == 200
    assert sign().status_code == 410


def test_other_packages_are_counted_once_each(client, auth, sign):
    sign(waiting=[SSL, *({"name": f"lib{n}", "new": "2", "now": "1", "security": False} for n in range(60))])
    shown = client.get("/api/updates-plan", headers=auth).json()
    others = shown["updates"][-1]
    assert others["name"] == "" and others["count"] == 60 and others["machines"] == ["Sign"] and len(others["names"]) == 40


# ------------------------------------------------------------------ who may do what
WAYS = [("GET", "", None), ("GET", "/month?ahead=1", None), ("PUT", "", {"wait_days": 3}), ("PUT", "/machines/agent:x", {}), ("POST", "/machines/agent:x/allow", {}), ("DELETE", "/machines/agent:x/allow", None),
        ("POST", "/pause", {"paused": True}), ("POST", "/hold", {}), ("POST", "/early", {}), ("POST", "/clear", {}), ("POST", "/accept", {"why": "it's fine"}), ("GET", "/runs/x/log", None)]


@pytest.mark.parametrize("method, where, body", WAYS)
def test_nobody_gets_in_without_signing_in_and_only_admins_do(client, method, where, body):
    from app import main

    assert client.request(method, f"/api/updates-plan{where}", json=body).status_code == 401
    person = main.users.add("Robin", "", "power", "a long password for robin")
    try:
        assert client.request(method, f"/api/updates-plan{where}", json=body, auth=("Robin", "a long password for robin")).status_code == 403
    finally:
        main.users.remove(person["id"])


def test_the_program_needs_a_code(client):
    assert client.get("/api/enrol/updates/linux").status_code == 403
    assert client.get("/api/enrol/updates/linux", headers={"X-Enrol-Code": "123-456-789"}).status_code in (403, 429)
    assert client.post("/api/enrol/updates", json={"code": "123-456-789", "csr": "x"}).status_code in (403, 429)


@pytest.mark.parametrize("change", [{"groups": {"bronze": {"week": 5}}}, {"groups": {"bronze": {"day": True}}}, {"groups": {"bronze": {"from": "19:00", "until": "19:30"}}}, {"groups": 5}, {"places": {}}, {"places": {"a": {"name": "", "days": [0], "open": "08:00", "shut": "18:00", "zone": "Europe/London"}}},
                                    {"places": {"a": {"name": "A", "days": [9], "open": "08:00", "shut": "18:00", "zone": "Europe/London"}}}, {"places": {"a": {"name": "A", "days": [0], "open": "08:00", "shut": "18:00", "zone": "Mars/Base"}}}, {"wait_days": 99}, {"wait_days": "soon"}, {"delay": {"hours": 8, "times": 99, "always_off": "ask"}}, {"delay": "never"}])
def test_a_choice_that_makes_no_sense_is_refused_in_words(client, auth, change):
    before = client.get("/api/updates-plan", headers=auth).json()["groups"]
    said = client.put("/api/updates-plan", headers=auth, json=change)
    assert said.status_code == 400 and len(said.json()["detail"]) > 10, said.text
    assert client.get("/api/updates-plan", headers=auth).json()["groups"] == before


def test_pausing_is_quick_and_carrying_on_needs_the_number_from_the_phone(browser):
    secret = switch_on(browser)[0]
    say = lambda **what: browser.post("/api/updates-plan/pause", json=what)
    assert browser.get("/api/state").json()["user"]["two_step"] is True
    assert say(paused=True).json()["paused"]["by"] == "admin", "stopping never asks"
    assert say(paused=False).status_code == 403 and say(paused=False, code="000000").status_code == 403
    assert say(paused=False, code=next_code(secret, 1)).json()["paused"] is None


def test_there_is_nothing_to_clear_when_nothing_failed(client, auth):
    assert client.post("/api/updates-plan/clear", headers=auth, json={}).status_code == 400
    assert client.post("/api/updates-plan/accept", headers=auth, json={"why": "it's fine"}).status_code == 400
    assert client.get("/api/updates-plan/runs/nope/log", headers=auth).status_code == 404
    assert client.post("/api/updates-plan/hold", headers=auth, json={"name": "not-there", "hold": True}).status_code == 404
